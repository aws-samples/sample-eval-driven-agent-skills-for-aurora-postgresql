"""Default-deny SQL allowlist for a read-mostly Aurora PostgreSQL MCP server.

This module is the *shape* layer of the safety model: given a SQL string, it
decides whether the statement's parsed form is one of a small set of known-safe
shapes. Anything else is denied by default.

It is deliberately self-contained — pure Python plus ``sqlparse`` and ``pgparse``, with no AWS,
network, or configuration dependencies — so it can run as the last line of
defense at the SQL execution chokepoint, and so it is trivial to unit-test
against an adversarial corpus (see ``tests/test_allowlist.py``).

Design: the check runs in two layers.

  1. A **denylist front pass** (``BLOCKED_PATTERNS``) — a conservative set of
     regexes that yield specific, human-readable reasons for the most dangerous
     constructs. It carries no "but allow if ..." escape hatch: an attacker
     controls the SQL string, so any sentinel they can append would defeat the
     rule.

     Layer 1 is for *message quality*, not for security on its own. Rules that
     key on a string literal can be evaded by assembling that literal at run
     time (``'data_' || 'directory'``, ``chr(...)``, a column reference).
     :func:`_concat_folded_variant` folds the common single-expression ``||``
     case, but the general problem is undecidable without executing SQL. Never
     add a rule here and consider a construct "handled" — if it must be
     stopped, it has to be stopped by shape in Layer 2.
  2. A **default-deny allowlist** (``_allowlist_check``) — the authority. A
     statement is permitted only if its parsed shape matches a known form. Read
     statements receive an additional PostgreSQL-AST pass that rejects every
     function call except the explicit diagnostic built-in set below.

Public API:

    block_reason(sql) -> str | None   # reason if blocked, else None
    is_allowed(sql)   -> bool         # True iff not blocked
"""

from __future__ import annotations

import collections
import functools
import re
import string
from typing import Any

import pgparse
import sqlparse
from sqlparse.sql import Statement
from sqlparse.tokens import DDL, DML, Keyword

# =============================================================================
# PostgreSQL parse tree
# =============================================================================
#
# ``pgparse`` hands back libpg_query's JSON tree (PostgreSQL 17's own grammar) as nested dicts.
# This section gives the guard what it reads from that tree: node classes whose fields are
# attributes, a breadth-first ``Visitor``, and ``parse_sql``. It lives in this file because the
# Runtime image, the diagnostics ZIP and the testing kit each carry ``allowlist.py`` alone.
#
# Where libpg_query's JSON differs from a node object, this section hides it:
#
# - A zero, false or empty field is left out of the JSON. It reads as None, except the few whose
#   zero is a real value (``_ABSENT_FIELD_VALUES``).
# - A field that holds a struct rather than a ``Node *`` has no ``{"RangeVar": {...}}`` wrapper.
#   ``_UNTAGGED_FIELD_CLASSES`` gives each one its class.
# - Every offset in the JSON is in bytes. The guard slices text by characters, so the node's
#   ``location`` is not exposed, and ``stmt_location`` and ``stmt_len`` are converted.
# - Fields are read on first use, and the walk keeps its own stack, so a deeply nested statement
#   the parser accepts needs no recursion here.


class ParseError(Exception):
    """PostgreSQL's parser refused the text; ``str()`` is its message with the character index."""


_ABSENT_FIELD_VALUES: dict[tuple[str, str], Any] = {
    ("A_Expr", "kind"): "AEXPR_OP",
    ("BoolExpr", "boolop"): "AND_EXPR",
    ("JoinExpr", "jointype"): "JOIN_INNER",
    ("String", "sval"): "",
    ("Integer", "ival"): 0,
}

# BEGIN GENERATED NODE SCHEMA (scripts/generate-guard-node-schema.py)
#
# Source: libpg_query/srcdata/struct_defs.json and nodetypes.json in the pgparse 1.0.3
# source distribution, SHA-256 4f5e15f14d459d90cf38a4e594079db206f8e8c2dab8153f3700e9333d068af0.
# Regenerate after a pgparse upgrade, with the new source distribution:
#     python scripts/generate-guard-node-schema.py --write pgparse-<version>.tar.gz
#
# The field names of each node class. A name outside a class's set is not a field of it.
_SCHEMA_PGPARSE_VERSION = "1.0.3"
_NODE_FIELDS: dict[str, str] = {
    "Query": (
        "canSetTag commandType constraintDeps cteList distinctClause groupClause groupDistinct "
        "groupingSets hasAggs hasDistinctOn hasForUpdate hasModifyingCTE hasRecursive "
        "hasRowSecurity hasSubLinks hasTargetSRFs hasWindowFuncs havingQual isReturn jointree "
        "limitCount limitOffset limitOption mergeActionList mergeJoinCondition mergeTargetRelation "
        "onConflict override querySource resultRelation returningList rowMarks rtable rteperminfos "
        "setOperations sortClause stmt_len stmt_location targetList utilityStmt windowClause "
        "withCheckOptions"
    ),
    "TypeName": "arrayBounds location names pct_type setof typeOid typemod typmods",
    "ColumnRef": "fields location",
    "ParamRef": "location number",
    "A_Expr": "kind lexpr location name rexpr",
    "TypeCast": "arg location typeName",
    "CollateClause": "arg collname location",
    "RoleSpec": "location rolename roletype",
    "FuncCall": (
        "agg_distinct agg_filter agg_order agg_star agg_within_group args func_variadic funcformat "
        "funcname location over"
    ),
    "A_Star": "",
    "A_Indices": "is_slice lidx uidx",
    "A_Indirection": "arg indirection",
    "A_ArrayExpr": "elements location",
    "ResTarget": "indirection location name val",
    "MultiAssignRef": "colno ncolumns source",
    "SortBy": "location node sortby_dir sortby_nulls useOp",
    "WindowDef": (
        "endOffset frameOptions location name orderClause partitionClause refname startOffset"
    ),
    "RangeSubselect": "alias lateral subquery",
    "RangeFunction": "alias coldeflist functions is_rowsfrom lateral ordinality",
    "RangeTableFunc": "alias columns docexpr lateral location namespaces rowexpr",
    "RangeTableFuncCol": "coldefexpr colexpr colname for_ordinality is_not_null location typeName",
    "RangeTableSample": "args location method relation repeatable",
    "ColumnDef": (
        "collClause collOid colname compression constraints cooked_default fdwoptions generated "
        "identity identitySequence inhcount is_from_type is_local is_not_null location raw_default "
        "storage storage_name typeName"
    ),
    "TableLikeClause": "options relation relationOid",
    "IndexElem": "collation expr indexcolname name nulls_ordering opclass opclassopts ordering",
    "DefElem": "arg defaction defname defnamespace location",
    "LockingClause": "lockedRels strength waitPolicy",
    "XmlSerialize": "expr indent location typeName xmloption",
    "PartitionElem": "collation expr location name opclass",
    "PartitionSpec": "location partParams strategy",
    "PartitionBoundSpec": (
        "is_default listdatums location lowerdatums modulus remainder strategy upperdatums"
    ),
    "PartitionRangeDatum": "kind location value",
    "SinglePartitionSpec": "",
    "PartitionCmd": "bound concurrent name",
    "RangeTblEntry": (
        "alias colcollations coltypes coltypmods ctelevelsup ctename enrname enrtuples eref "
        "funcordinality functions inFromCl inh join_using_alias joinaliasvars joinleftcols "
        "joinmergedcols joinrightcols jointype lateral perminfoindex relid relkind rellockmode "
        "rtekind securityQuals security_barrier self_reference subquery tablefunc tablesample "
        "values_lists"
    ),
    "RTEPermissionInfo": (
        "checkAsUser inh insertedCols relid requiredPerms selectedCols updatedCols"
    ),
    "RangeTblFunction": (
        "funccolcollations funccolcount funccolnames funccoltypes funccoltypmods funcexpr "
        "funcparams"
    ),
    "TableSampleClause": "args repeatable tsmhandler",
    "WithCheckOption": "cascaded kind polname qual relname",
    "SortGroupClause": "eqop hashable nulls_first sortop tleSortGroupRef",
    "GroupingSet": "content kind location",
    "WindowClause": (
        "copiedOrder endInRangeFunc endOffset frameOptions inRangeAsc inRangeColl "
        "inRangeNullsFirst name orderClause partitionClause refname startInRangeFunc startOffset "
        "winref"
    ),
    "RowMarkClause": "pushedDown rti strength waitPolicy",
    "WithClause": "ctes location recursive",
    "InferClause": "conname indexElems location whereClause",
    "OnConflictClause": "action infer location targetList whereClause",
    "CTESearchClause": "location search_breadth_first search_col_list search_seq_column",
    "CTECycleClause": (
        "cycle_col_list cycle_mark_collation cycle_mark_column cycle_mark_default cycle_mark_neop "
        "cycle_mark_type cycle_mark_typmod cycle_mark_value cycle_path_column location"
    ),
    "CommonTableExpr": (
        "aliascolnames ctecolcollations ctecolnames ctecoltypes ctecoltypmods ctematerialized "
        "ctename ctequery cterecursive cterefcount cycle_clause location search_clause"
    ),
    "MergeWhenClause": "commandType condition matchKind override targetList values",
    "TriggerTransition": "isNew isTable name",
    "JsonOutput": "returning typeName",
    "JsonArgument": "name val",
    "JsonFuncExpr": (
        "column_name context_item location on_empty on_error op output passing pathspec quotes "
        "wrapper"
    ),
    "JsonTablePathSpec": "location name name_location string",
    "JsonTable": "alias columns context_item lateral location on_error passing pathspec",
    "JsonTableColumn": (
        "coltype columns format location name on_empty on_error pathspec quotes typeName wrapper"
    ),
    "JsonKeyValue": "key value",
    "JsonParseExpr": "expr location output unique_keys",
    "JsonScalarExpr": "expr location output",
    "JsonSerializeExpr": "expr location output",
    "JsonObjectConstructor": "absent_on_null exprs location output unique",
    "JsonArrayConstructor": "absent_on_null exprs location output",
    "JsonArrayQueryConstructor": "absent_on_null format location output query",
    "JsonAggConstructor": "agg_filter agg_order location output over",
    "JsonObjectAgg": "absent_on_null arg constructor unique",
    "JsonArrayAgg": "absent_on_null arg constructor",
    "RawStmt": "stmt stmt_len stmt_location",
    "InsertStmt": "cols onConflictClause override relation returningList selectStmt withClause",
    "DeleteStmt": "relation returningList usingClause whereClause withClause",
    "UpdateStmt": "fromClause relation returningList targetList whereClause withClause",
    "MergeStmt": "joinCondition mergeWhenClauses relation returningList sourceRelation withClause",
    "SelectStmt": (
        "all distinctClause fromClause groupClause groupDistinct havingClause intoClause larg "
        "limitCount limitOffset limitOption lockingClause op rarg sortClause targetList "
        "valuesLists whereClause windowClause withClause"
    ),
    "SetOperationStmt": "all colCollations colTypes colTypmods groupClauses larg op rarg",
    "ReturnStmt": "returnval",
    "PLAssignStmt": "indirection location name nnames val",
    "CreateSchemaStmt": "authrole if_not_exists schemaElts schemaname",
    "AlterTableStmt": "cmds missing_ok objtype relation",
    "ReplicaIdentityStmt": "identity_type name",
    "AlterTableCmd": "behavior def missing_ok name newowner num recurse subtype",
    "AlterCollationStmt": "collname",
    "AlterDomainStmt": "behavior def missing_ok name subtype typeName",
    "GrantStmt": (
        "behavior grant_option grantees grantor is_grant objects objtype privileges targtype"
    ),
    "ObjectWithArgs": "args_unspecified objargs objfuncargs objname",
    "AccessPriv": "cols priv_name",
    "GrantRoleStmt": "behavior granted_roles grantee_roles grantor is_grant opt",
    "AlterDefaultPrivilegesStmt": "action options",
    "CopyStmt": "attlist filename is_from is_program options query relation whereClause",
    "VariableSetStmt": "args is_local kind name",
    "VariableShowStmt": "name",
    "CreateStmt": (
        "accessMethod constraints if_not_exists inhRelations ofTypename oncommit options partbound "
        "partspec relation tableElts tablespacename"
    ),
    "Constraint": (
        "access_method conname contype cooked_expr deferrable exclusions fk_attrs fk_del_action "
        "fk_del_set_cols fk_matchtype fk_upd_action generated_when including indexname indexspace "
        "inhcount initdeferred initially_valid is_no_inherit keys location nulls_not_distinct "
        "old_conpfeqop old_pktable_oid options pk_attrs pktable raw_expr reset_default_tblspc "
        "skip_validation where_clause"
    ),
    "CreateTableSpaceStmt": "location options owner tablespacename",
    "DropTableSpaceStmt": "missing_ok tablespacename",
    "AlterTableSpaceOptionsStmt": "isReset options tablespacename",
    "AlterTableMoveAllStmt": "new_tablespacename nowait objtype orig_tablespacename roles",
    "CreateExtensionStmt": "extname if_not_exists options",
    "AlterExtensionStmt": "extname options",
    "AlterExtensionContentsStmt": "action extname object objtype",
    "CreateFdwStmt": "fdwname func_options options",
    "AlterFdwStmt": "fdwname func_options options",
    "CreateForeignServerStmt": "fdwname if_not_exists options servername servertype version",
    "AlterForeignServerStmt": "has_version options servername version",
    "CreateForeignTableStmt": "base options servername",
    "CreateUserMappingStmt": "if_not_exists options servername user",
    "AlterUserMappingStmt": "options servername user",
    "DropUserMappingStmt": "missing_ok servername user",
    "ImportForeignSchemaStmt": (
        "list_type local_schema options remote_schema server_name table_list"
    ),
    "CreatePolicyStmt": "cmd_name permissive policy_name qual roles table with_check",
    "AlterPolicyStmt": "policy_name qual roles table with_check",
    "CreateAmStmt": "amname amtype handler_name",
    "CreateTrigStmt": (
        "args columns constrrel deferrable events funcname initdeferred isconstraint relation "
        "replace row timing transitionRels trigname whenClause"
    ),
    "CreateEventTrigStmt": "eventname funcname trigname whenclause",
    "AlterEventTrigStmt": "tgenabled trigname",
    "CreatePLangStmt": "plhandler plinline plname pltrusted plvalidator replace",
    "CreateRoleStmt": "options role stmt_type",
    "AlterRoleStmt": "action options role",
    "AlterRoleSetStmt": "database role setstmt",
    "DropRoleStmt": "missing_ok roles",
    "CreateSeqStmt": "for_identity if_not_exists options ownerId sequence",
    "AlterSeqStmt": "for_identity missing_ok options sequence",
    "DefineStmt": "args definition defnames if_not_exists kind oldstyle replace",
    "CreateDomainStmt": "collClause constraints domainname typeName",
    "CreateOpClassStmt": "amname datatype isDefault items opclassname opfamilyname",
    "CreateOpClassItem": "class_args itemtype name number order_family storedtype",
    "CreateOpFamilyStmt": "amname opfamilyname",
    "AlterOpFamilyStmt": "amname isDrop items opfamilyname",
    "DropStmt": "behavior concurrent missing_ok objects removeType",
    "TruncateStmt": "behavior relations restart_seqs",
    "CommentStmt": "comment object objtype",
    "SecLabelStmt": "label object objtype provider",
    "DeclareCursorStmt": "options portalname query",
    "ClosePortalStmt": "portalname",
    "FetchStmt": "direction howMany ismove portalname",
    "IndexStmt": (
        "accessMethod concurrent deferrable excludeOpNames idxcomment idxname if_not_exists "
        "indexIncludingParams indexOid indexParams initdeferred isconstraint nulls_not_distinct "
        "oldCreateSubid oldFirstRelfilelocatorSubid oldNumber options primary relation "
        "reset_default_tblspc tableSpace transformed unique whereClause"
    ),
    "CreateStatsStmt": "defnames exprs if_not_exists relations stat_types stxcomment transformed",
    "StatsElem": "expr name",
    "AlterStatsStmt": "defnames missing_ok stxstattarget",
    "CreateFunctionStmt": "funcname is_procedure options parameters replace returnType sql_body",
    "FunctionParameter": "argType defexpr mode name",
    "AlterFunctionStmt": "actions func objtype",
    "DoStmt": "args",
    "InlineCodeBlock": "atomic langIsTrusted langOid source_text",
    "CallStmt": "funccall funcexpr outargs",
    "CallContext": "atomic",
    "RenameStmt": "behavior missing_ok newname object relation relationType renameType subname",
    "AlterObjectDependsStmt": "extname object objectType relation remove",
    "AlterObjectSchemaStmt": "missing_ok newschema object objectType relation",
    "AlterOwnerStmt": "newowner object objectType relation",
    "AlterOperatorStmt": "opername options",
    "AlterTypeStmt": "options typeName",
    "RuleStmt": "actions event instead relation replace rulename whereClause",
    "NotifyStmt": "conditionname payload",
    "ListenStmt": "conditionname",
    "UnlistenStmt": "conditionname",
    "TransactionStmt": "chain gid kind location options savepoint_name",
    "CompositeTypeStmt": "coldeflist typevar",
    "CreateEnumStmt": "typeName vals",
    "CreateRangeStmt": "params typeName",
    "AlterEnumStmt": "newVal newValIsAfter newValNeighbor oldVal skipIfNewValExists typeName",
    "ViewStmt": "aliases options query replace view withCheckOption",
    "LoadStmt": "filename",
    "CreatedbStmt": "dbname options",
    "AlterDatabaseStmt": "dbname options",
    "AlterDatabaseRefreshCollStmt": "dbname",
    "AlterDatabaseSetStmt": "dbname setstmt",
    "DropdbStmt": "dbname missing_ok options",
    "AlterSystemStmt": "setstmt",
    "ClusterStmt": "indexname params relation",
    "VacuumStmt": "is_vacuumcmd options rels",
    "VacuumRelation": "oid relation va_cols",
    "ExplainStmt": "options query",
    "CreateTableAsStmt": "if_not_exists into is_select_into objtype query",
    "RefreshMatViewStmt": "concurrent relation skipData",
    "CheckPointStmt": "",
    "DiscardStmt": "target",
    "LockStmt": "mode nowait relations",
    "ConstraintsSetStmt": "constraints deferred",
    "ReindexStmt": "kind name params relation",
    "CreateConversionStmt": "conversion_name def for_encoding_name func_name to_encoding_name",
    "CreateCastStmt": "context func inout sourcetype targettype",
    "CreateTransformStmt": "fromsql lang replace tosql type_name",
    "PrepareStmt": "argtypes name query",
    "ExecuteStmt": "name params",
    "DeallocateStmt": "isall location name",
    "DropOwnedStmt": "behavior roles",
    "ReassignOwnedStmt": "newrole roles",
    "AlterTSDictionaryStmt": "dictname options",
    "AlterTSConfigurationStmt": "cfgname dicts kind missing_ok override replace tokentype",
    "PublicationTable": "columns relation whereClause",
    "PublicationObjSpec": "location name pubobjtype pubtable",
    "CreatePublicationStmt": "for_all_tables options pubname pubobjects",
    "AlterPublicationStmt": "action for_all_tables options pubname pubobjects",
    "CreateSubscriptionStmt": "conninfo options publication subname",
    "AlterSubscriptionStmt": "conninfo kind options publication subname",
    "DropSubscriptionStmt": "behavior missing_ok subname",
    "Alias": "aliasname colnames",
    "RangeVar": "alias catalogname inh location relname relpersistence schemaname",
    "TableFunc": (
        "colcollations coldefexprs colexprs colnames coltypes coltypmods colvalexprs docexpr "
        "functype location notnulls ns_names ns_uris ordinalitycol passingvalexprs plan rowexpr"
    ),
    "IntoClause": "accessMethod colNames onCommit options rel skipData tableSpaceName viewQuery",
    "Var": "location varattno varcollid varlevelsup varno varnullingrels vartype vartypmod xpr",
    "Const": (
        "constbyval constcollid constisnull constlen consttype consttypmod constvalue location xpr"
    ),
    "Param": "location paramcollid paramid paramkind paramtype paramtypmod xpr",
    "Aggref": (
        "aggargtypes aggcollid aggdirectargs aggdistinct aggfilter aggfnoid aggkind agglevelsup "
        "aggno aggorder aggsplit aggstar aggtransno aggtype aggvariadic args inputcollid location "
        "xpr"
    ),
    "GroupingFunc": "agglevelsup args location refs xpr",
    "WindowFunc": (
        "aggfilter args inputcollid location runCondition winagg wincollid winfnoid winref winstar "
        "wintype xpr"
    ),
    "WindowFuncRunCondition": "arg inputcollid opno wfunc_left xpr",
    "MergeSupportFunc": "location msfcollid msftype xpr",
    "SubscriptingRef": (
        "refassgnexpr refcollid refcontainertype refelemtype refexpr reflowerindexpr refrestype "
        "reftypmod refupperindexpr xpr"
    ),
    "FuncExpr": (
        "args funccollid funcformat funcid funcresulttype funcretset funcvariadic inputcollid "
        "location xpr"
    ),
    "NamedArgExpr": "arg argnumber location name xpr",
    "OpExpr": "args inputcollid location opcollid opno opresulttype opretset xpr",
    "ScalarArrayOpExpr": "args inputcollid location opno useOr xpr",
    "BoolExpr": "args boolop location xpr",
    "SubLink": "location operName subLinkId subLinkType subselect testexpr xpr",
    "SubPlan": (
        "args firstColCollation firstColType firstColTypmod parParam parallel_safe paramIds "
        "per_call_cost plan_id plan_name setParam startup_cost subLinkType testexpr unknownEqFalse "
        "useHashTable xpr"
    ),
    "AlternativeSubPlan": "subplans xpr",
    "FieldSelect": "arg fieldnum resultcollid resulttype resulttypmod xpr",
    "FieldStore": "arg fieldnums newvals resulttype xpr",
    "RelabelType": "arg location relabelformat resultcollid resulttype resulttypmod xpr",
    "CoerceViaIO": "arg coerceformat location resultcollid resulttype xpr",
    "ArrayCoerceExpr": (
        "arg coerceformat elemexpr location resultcollid resulttype resulttypmod xpr"
    ),
    "ConvertRowtypeExpr": "arg convertformat location resulttype xpr",
    "CollateExpr": "arg collOid location xpr",
    "CaseExpr": "arg args casecollid casetype defresult location xpr",
    "CaseWhen": "expr location result xpr",
    "CaseTestExpr": "collation typeId typeMod xpr",
    "ArrayExpr": "array_collid array_typeid element_typeid elements location multidims xpr",
    "RowExpr": "args colnames location row_format row_typeid xpr",
    "RowCompareExpr": "inputcollids largs opfamilies opnos rargs rctype xpr",
    "CoalesceExpr": "args coalescecollid coalescetype location xpr",
    "MinMaxExpr": "args inputcollid location minmaxcollid minmaxtype op xpr",
    "SQLValueFunction": "location op type typmod xpr",
    "XmlExpr": "arg_names args indent location name named_args op type typmod xmloption xpr",
    "JsonFormat": "encoding format_type location",
    "JsonReturning": "format typid typmod",
    "JsonValueExpr": "format formatted_expr raw_expr",
    "JsonConstructorExpr": "absent_on_null args coercion func location returning type unique xpr",
    "JsonIsPredicate": "expr format item_type location unique_keys",
    "JsonBehavior": "btype coerce expr location",
    "JsonExpr": (
        "collation column_name format formatted_expr location omit_quotes on_empty on_error op "
        "passing_names passing_values path_spec returning use_io_coercion use_json_coercion "
        "wrapper xpr"
    ),
    "JsonTablePath": "name value",
    "JsonTablePathScan": "child colMax colMin errorOnError path plan",
    "JsonTableSiblingJoin": "lplan plan rplan",
    "NullTest": "arg argisrow location nulltesttype xpr",
    "BooleanTest": "arg booltesttype location xpr",
    "MergeAction": "commandType matchKind override qual targetList updateColnos",
    "CoerceToDomain": "arg coercionformat location resultcollid resulttype resulttypmod xpr",
    "CoerceToDomainValue": "collation location typeId typeMod xpr",
    "SetToDefault": "collation location typeId typeMod xpr",
    "CurrentOfExpr": "cursor_name cursor_param cvarno xpr",
    "NextValueExpr": "seqid typeId xpr",
    "InferenceElem": "expr infercollid inferopclass xpr",
    "TargetEntry": "expr resjunk resname resno resorigcol resorigtbl ressortgroupref xpr",
    "RangeTblRef": "rtindex",
    "JoinExpr": "alias isNatural join_using_alias jointype larg quals rarg rtindex usingClause",
    "FromExpr": "fromlist quals",
    "OnConflictExpr": (
        "action arbiterElems arbiterWhere constraint exclRelIndex exclRelTlist onConflictSet "
        "onConflictWhere"
    ),
    "Integer": "ival",
    "Float": "fval",
    "Boolean": "boolval",
    "String": "sval",
    "BitString": "bsval",
    "A_Const": "isnull val",
    "List": "items",
}

# The class of each struct-valued field, which the JSON leaves untagged: the field's
# "Parent.field" names, by the class they hold.
_UNTAGGED_FIELD_CLASSES: dict[str, str] = {
    "Alias": (
        "JoinExpr.alias JoinExpr.join_using_alias JsonTable.alias RangeFunction.alias "
        "RangeSubselect.alias RangeTableFunc.alias RangeTblEntry.alias RangeTblEntry.eref "
        "RangeTblEntry.join_using_alias RangeVar.alias"
    ),
    "Bitmapset": (
        "RTEPermissionInfo.insertedCols RTEPermissionInfo.selectedCols "
        "RTEPermissionInfo.updatedCols RangeTblFunction.funcparams TableFunc.notnulls "
        "Var.varnullingrels"
    ),
    "CTECycleClause": "CommonTableExpr.cycle_clause",
    "CTESearchClause": "CommonTableExpr.search_clause",
    "CollateClause": "ColumnDef.collClause CreateDomainStmt.collClause",
    "Const": "JsonTablePath.value",
    "CreateStmt": "CreateForeignTableStmt.base",
    "FromExpr": "Query.jointree",
    "FuncCall": "CallStmt.funccall",
    "FuncExpr": "CallStmt.funcexpr",
    "GrantStmt": "AlterDefaultPrivilegesStmt.action",
    "InferClause": "OnConflictClause.infer",
    "IntoClause": "CreateTableAsStmt.into SelectStmt.intoClause",
    "JsonAggConstructor": "JsonArrayAgg.constructor JsonObjectAgg.constructor",
    "JsonBehavior": (
        "JsonExpr.on_empty JsonExpr.on_error JsonFuncExpr.on_empty JsonFuncExpr.on_error "
        "JsonTable.on_error JsonTableColumn.on_empty JsonTableColumn.on_error"
    ),
    "JsonFormat": (
        "JsonArrayQueryConstructor.format JsonExpr.format JsonIsPredicate.format "
        "JsonReturning.format JsonTableColumn.format JsonValueExpr.format"
    ),
    "JsonKeyValue": "JsonObjectAgg.arg",
    "JsonOutput": (
        "JsonAggConstructor.output JsonArrayConstructor.output JsonArrayQueryConstructor.output "
        "JsonFuncExpr.output JsonObjectConstructor.output JsonParseExpr.output "
        "JsonScalarExpr.output JsonSerializeExpr.output"
    ),
    "JsonReturning": "JsonConstructorExpr.returning JsonExpr.returning JsonOutput.returning",
    "JsonTablePath": "JsonTablePathScan.path",
    "JsonTablePathSpec": "JsonTable.pathspec JsonTableColumn.pathspec",
    "JsonValueExpr": (
        "JsonArgument.val JsonArrayAgg.arg JsonFuncExpr.context_item JsonKeyValue.value "
        "JsonParseExpr.expr JsonSerializeExpr.expr JsonTable.context_item"
    ),
    "ObjectWithArgs": (
        "AlterFunctionStmt.func AlterOperatorStmt.opername CreateCastStmt.func "
        "CreateOpClassItem.name CreateTransformStmt.fromsql CreateTransformStmt.tosql"
    ),
    "OnConflictClause": "InsertStmt.onConflictClause",
    "OnConflictExpr": "Query.onConflict",
    "PartitionBoundSpec": "CreateStmt.partbound PartitionCmd.bound",
    "PartitionSpec": "CreateStmt.partspec",
    "PublicationTable": "PublicationObjSpec.pubtable",
    "Query": "RangeTblEntry.subquery",
    "RangeVar": (
        "AlterObjectDependsStmt.relation AlterObjectSchemaStmt.relation AlterOwnerStmt.relation "
        "AlterPolicyStmt.table AlterSeqStmt.sequence AlterTableStmt.relation ClusterStmt.relation "
        "ColumnDef.identitySequence CompositeTypeStmt.typevar Constraint.pktable CopyStmt.relation "
        "CreatePolicyStmt.table CreateSeqStmt.sequence CreateStmt.relation "
        "CreateTrigStmt.constrrel CreateTrigStmt.relation DeleteStmt.relation IndexStmt.relation "
        "InsertStmt.relation IntoClause.rel MergeStmt.relation PartitionCmd.name "
        "PublicationTable.relation RefreshMatViewStmt.relation ReindexStmt.relation "
        "RenameStmt.relation RuleStmt.relation TableLikeClause.relation UpdateStmt.relation "
        "VacuumRelation.relation ViewStmt.view"
    ),
    "RoleSpec": (
        "AlterOwnerStmt.newowner AlterRoleSetStmt.role AlterRoleStmt.role AlterTableCmd.newowner "
        "AlterUserMappingStmt.user CreateSchemaStmt.authrole CreateTableSpaceStmt.owner "
        "CreateUserMappingStmt.user DropUserMappingStmt.user GrantRoleStmt.grantor "
        "GrantStmt.grantor ReassignOwnedStmt.newrole"
    ),
    "SelectStmt": "PLAssignStmt.val SelectStmt.larg SelectStmt.rarg",
    "String": "AlterObjectDependsStmt.extname",
    "TableFunc": "RangeTblEntry.tablefunc",
    "TableSampleClause": "RangeTblEntry.tablesample",
    "TypeName": (
        "ColumnDef.typeName CreateCastStmt.sourcetype CreateCastStmt.targettype "
        "CreateDomainStmt.typeName CreateFunctionStmt.returnType CreateOpClassItem.storedtype "
        "CreateOpClassStmt.datatype CreateStmt.ofTypename CreateTransformStmt.type_name "
        "FunctionParameter.argType JsonOutput.typeName JsonTableColumn.typeName "
        "RangeTableFuncCol.typeName TypeCast.typeName XmlSerialize.typeName"
    ),
    "VariableSetStmt": (
        "AlterDatabaseSetStmt.setstmt AlterRoleSetStmt.setstmt AlterSystemStmt.setstmt"
    ),
    "WindowDef": "FuncCall.over JsonAggConstructor.over",
    "WithClause": (
        "DeleteStmt.withClause InsertStmt.withClause MergeStmt.withClause SelectStmt.withClause "
        "UpdateStmt.withClause"
    ),
}
# END GENERATED NODE SCHEMA

_UNTAGGED_FIELDS: dict[tuple[str, str], str] = {
    (parent, field): node_class
    for node_class, names in _UNTAGGED_FIELD_CLASSES.items()
    for parent, field in (name.split(".") for name in names.split())
}
_FIELD_NAMES: dict[str, frozenset[str]] = {
    node_class: frozenset(names.split()) for node_class, names in _NODE_FIELDS.items()
}
# A node whose class the schema does not name (an untagged struct from a newer ``pgparse``)
# accepts any field some class has.
_ANY_FIELD_NAME: frozenset[str] = frozenset().union(*_FIELD_NAMES.values())

# The key an ``A_Const`` holds its value under, and the node class that value is.
_CONSTANT_VALUE_CLASSES: dict[str, str] = {
    "sval": "String",
    "ival": "Integer",
    "fval": "Float",
    "boolval": "Boolean",
    "bsval": "BitString",
}

# The node classes the guard names. ``ast.<name>`` outside this set is an error, so a misspelt
# class cannot quietly match nothing.
_GUARD_NODE_CLASSES: frozenset[str] = frozenset(
    {
        "A_Const",
        "A_Expr",
        "BoolExpr",
        "CollateClause",
        "ColumnRef",
        "ExplainStmt",
        "FuncCall",
        "IndexStmt",
        "Integer",
        "JoinExpr",
        "RangeVar",
        "ReindexStmt",
        "SelectStmt",
        "String",
        "TypeCast",
        "VacuumStmt",
        "VariableSetStmt",
        "VariableShowStmt",
    }
)

# The enum values the guard compares, as libpg_query's JSON spells them.
_AEXPR_OP = "AEXPR_OP"
_AEXPR_IN = "AEXPR_IN"
_AEXPR_LIKE = "AEXPR_LIKE"
_AND_EXPR = "AND_EXPR"
_OR_EXPR = "OR_EXPR"
_JOIN_INNER = "JOIN_INNER"
_JOIN_LEFT = "JOIN_LEFT"
_JOIN_RIGHT = "JOIN_RIGHT"


class _Node:
    """One parse-tree node. A field reads as an attribute, and an absent field as None. A name
    that is not a field of the node's class raises ``AttributeError``, as ``pglast`` did, so a
    misspelt field in a rule fails the guard closed instead of reading as absent."""

    _tag = ""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        value = _field_value(self, name)
        self.__dict__[name] = value
        return value


@functools.cache
def _node_class(tag: str) -> type[_Node]:
    """The class of the nodes JSON names ``tag``; one class per name, so ``isinstance`` and a
    dict keyed by ``type(node)`` work, and ``type(node).__name__`` is the name PostgreSQL uses."""
    return type(tag or "Node", (_Node,), {"_tag": tag})


class _NodeClasses:
    """``ast.SelectStmt`` and the other classes the guard names."""

    def __getattr__(self, name: str) -> type[_Node]:
        if name not in _GUARD_NODE_CLASSES:
            raise AttributeError(f"the guard names no node class {name!r}")
        return _node_class(name)


ast = _NodeClasses()


def _field_value(node: _Node, name: str) -> Any:
    """What ``node.<name>`` reads as, from the JSON the node was built on."""
    if name == "location":
        return None
    if name not in _FIELD_NAMES.get(node._tag, _ANY_FIELD_NAME):
        raise AttributeError(f"{node._tag or 'a node'} has no field {name!r}")
    if node._tag == "A_Const" and name == "val":
        for key, tag in _CONSTANT_VALUE_CLASSES.items():
            if key in node._data:
                return _node_class(tag)(node._data[key])
        return None
    if name not in node._data:
        return _ABSENT_FIELD_VALUES.get((node._tag, name))
    return _wrap(node._data[name], node._tag, name)


def _wrap(value: Any, parent: str, field: str) -> Any:
    """A JSON field value as nodes: a list as a tuple, a ``{"Tag": {...}}`` as that class."""
    if isinstance(value, list):
        return tuple(_wrap(item, parent, field) for item in value)
    if not isinstance(value, dict):
        return value
    if not value:
        return None
    if len(value) == 1:
        tag, body = next(iter(value.items()))
        if tag[:1].isupper() and isinstance(body, dict):
            if tag == "List":
                return tuple(_wrap(item, parent, field) for item in body.get("items", ()))
            return _node_class(tag)(body)
    return _node_class(_UNTAGGED_FIELDS.get((parent, field), ""))(value)


def _children(node: _Node) -> list[Any]:
    """The nodes and tuples under ``node``, in the order the JSON gives its fields."""
    if node._tag == "A_Const":
        return [node.val]
    found = []
    for key in node._data:
        value = getattr(node, key)
        if isinstance(value, (_Node, tuple)):
            found.append(value)
    return found


class Visitor:
    """Walk a tree breadth first: ``visit_<Class>(ancestors, node)`` runs for each node of that
    class. The order is the one the guard has always walked in, and some rules depend on it: a
    node is visited before the nodes under it, a node's fields are queued in the order of the
    JSON's fields, and a tuple's own nodes are visited together, in order."""

    def __call__(self, tree: Any) -> None:
        todo = collections.deque([tree])
        while todo:
            value = todo.popleft()
            for item in value if isinstance(value, tuple) else (value,):
                if isinstance(item, _Node):
                    visit = getattr(self, f"visit_{item._tag}", None)
                    if visit is not None:
                        visit((), item)
                    todo.extend(_children(item))
                elif isinstance(item, tuple):
                    todo.extend(x for x in item if isinstance(x, (_Node, tuple)))


def _characters_before(raw: bytes, offset: int) -> int:
    """How many characters of ``raw`` (UTF-8) come before the byte ``offset``."""
    return offset if raw.isascii() else len(raw[:offset].decode("utf-8"))


def _raw_statement(entry: dict[str, Any], raw: bytes) -> _Node:
    """One ``RawStmt``, with ``stmt_location`` and ``stmt_len`` converted to characters."""
    statement = _node_class("RawStmt")(entry)
    start = entry.get("stmt_location", 0)
    length = entry.get("stmt_len", 0)
    statement.__dict__["stmt_location"] = _characters_before(raw, start)
    statement.__dict__["stmt_len"] = (
        _characters_before(raw, start + length) - _characters_before(raw, start) if length else 0
    )
    return statement


def _parse_error_text(exc: pgparse.PGQueryError, raw: bytes) -> str:
    """The parser's message, with ``, at index N`` when it names a place in the text. The index
    counts the characters in the first ``position - 1`` bytes of the text, which is how the
    guard has always worded it; PostgreSQL's own position counts characters."""
    offset = (exc.position or 0) - 1
    if offset < 0 or offset >= len(raw):
        return str(exc.message)
    return f"{exc.message}, at index {len(raw[:offset].decode('utf-8', 'ignore'))}"


def parse_sql(sql: str) -> tuple[Any, ...]:
    """Parse ``sql`` with PostgreSQL 17's grammar into one ``RawStmt`` per statement.

    Raises:
        ParseError: The text is not valid PostgreSQL, with the parser's own message.
    """
    raw = sql.encode("utf-8")
    try:
        statements = pgparse.parse(sql)
    except pgparse.PGQueryError as exc:
        raise ParseError(_parse_error_text(exc, raw)) from None
    return tuple(_raw_statement(entry, raw) for entry in statements)


# =============================================================================
# Layer 1 — denylist front pass (specific, human-readable reasons)
# =============================================================================

# The relations that hold password hashes and the settings that disclose the host's files or
# commands. Layer 1 reads them from the statement's text; Layer 2 reads the same names from the
# parse tree (``_SensitiveNameVisitor``), so a spelling the text rules miss still names them.
# ``pg_user_mapping`` is the base catalog under the ``pg_user_mappings`` view; both name a server
# credential, so both are refused.
_CREDENTIAL_CATALOGS: tuple[str, ...] = (
    "pg_authid",
    "pg_shadow",
    "pg_user_mappings",
    "pg_user_mapping",
)
_SENSITIVE_SETTINGS: tuple[str, ...] = (
    "archive_command",
    "archive_cleanup_command",
    "restore_command",
    "ssl_passphrase_command",
    "ssl_key_file",
    "ssl_cert_file",
    "ssl_ca_file",
    "ssl_crl_file",
    "ssl_dh_params_file",
    "config_file",
    "hba_file",
    "ident_file",
    "data_directory",
    "dynamic_library_path",
    "krb_server_keyfile",
    # Settings that name a path, run a command or can embed a password: ``primary_conninfo`` is a
    # connection string, and the rest are directories, files, libraries and shell commands.
    "primary_conninfo",
    "recovery_end_command",
    "log_directory",
    "log_filename",
    "unix_socket_directories",
    "external_pid_file",
    "ssl_crl_dir",
    "archive_library",
    "promote_trigger_file",
    "stats_temp_directory",
)
_SENSITIVE_SETTING_ALTERNATIVES = "|".join(_SENSITIVE_SETTINGS)

# A setting whose name starts with one of these is permitted too: the autovacuum family (the
# wraparound horizon and the dead-tuple thresholds, Sunday). Every member is a tuning number, and a
# test holds the sensitive settings outside every family.
_ALLOWED_SETTING_FAMILIES: tuple[str, ...] = ("autovacuum",)


_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def _setting_key(name: str) -> str:
    """A setting name in the case PostgreSQL compares it by: ASCII letters only. ``str.lower``
    would also fold ``U+212A`` (Kelvin sign) to ``k``, a name PostgreSQL does not read as one."""
    return name.translate(_ASCII_LOWER)


def _setting_is_listed(name: str) -> bool:
    """True when ``name`` is a permitted setting, whatever its case."""
    low = _setting_key(name)
    return low in _ALLOWED_SETTINGS or low.startswith(_ALLOWED_SETTING_FAMILIES)


# The views that show the contents of the server's configuration files. Layer 2 refuses them by
# the relation PostgreSQL resolves, whatever the schema, quoting, case or Unicode escape.
_CONFIG_FILE_VIEWS: frozenset[str] = frozenset(
    {"pg_file_settings", "pg_hba_file_rules", "pg_ident_file_mappings"}
)

# The only settings ``current_setting`` may read: what the labs' own queries, the agent's
# diagnostics and the guardrail's tools ask for, none of which names a file, a command or a key.
# A setting is added when a lab needs it, never because it looks harmless.
_ALLOWED_SETTINGS: frozenset[str] = frozenset(
    {
        # Connections and timeouts (Midweek, Friday).
        "max_connections",
        "superuser_reserved_connections",
        "statement_timeout",
        "lock_timeout",
        "idle_in_transaction_session_timeout",
        "idle_session_timeout",
        "transaction_timeout",
        "deadlock_timeout",
        "tcp_keepalives_idle",
        "track_activity_query_size",
        "application_name",
        # What the session is allowed to do, read before a write is attempted.
        "transaction_read_only",
        "default_transaction_read_only",
        "transaction_isolation",
        # Logical decoding and WAL retention (Sunday).
        "wal_level",
        "max_replication_slots",
        "max_slot_wal_keep_size",
        "rds.logical_replication",
        # Autovacuum logging, read beside the autovacuum family when the Sunday agent diagnoses
        # vacuum. An exact name: ``log_directory`` and ``log_filename`` are sensitive, so no
        # ``log`` prefix is a family.
        "log_autovacuum_min_duration",
        # What the agent's own reads of pg_settings asked for on the test events.
        "max_prepared_transactions",
        "rds.rds_superuser_reserved_connections",
        "rds.force_ssl",
        "shared_buffers",
        "work_mem",
        "effective_cache_size",
        "random_page_cost",
        "default_statistics_target",
        "enable_partition_pruning",
        "jit",
        "track_io_timing",
        "pg_stat_statements.track",
        # Version and clock.
        "server_version",
        "server_version_num",
        "timezone",
        # Logging the agent reads when it explains a slow or blocked statement.
        "log_lock_waits",
        "log_min_duration_statement",
    }
)

# SQL patterns that are ALWAYS blocked. This is the regex fast path. It is
# deliberately conservative and must never carry an allow-if escape hatch.
# Statement *shape* checks that need parsing live in the allowlist layer below.
BLOCKED_PATTERNS = [
    (r"\bDROP\s+DATABASE\b", "DROP DATABASE is permanently blocked"),
    (r"\bDROP\s+SCHEMA\b", "DROP SCHEMA is permanently blocked"),
    # There is no safe TRUNCATE for an autonomous agent, and any "APPROVED"-style
    # sentinel is attacker-appendable.
    (r"\bTRUNCATE\b", "TRUNCATE is permanently blocked"),
    (r"\bALTER\s+SYSTEM\b", "ALTER SYSTEM is not supported on Aurora"),
    # COPY ... TO/FROM PROGRAM executes arbitrary shell commands on the host.
    (r"\bCOPY\b[\s\S]*?\bPROGRAM\b", "COPY ... PROGRAM (shell execution) is permanently blocked"),
    # Anonymous DO blocks run arbitrary PL/pgSQL and can wrap any forbidden
    # statement. Matches dollar-quoted and single-quoted bodies.
    (r"\bDO\b\s+(LANGUAGE\s+\w+\s+)?[\$']", "Anonymous DO blocks are not permitted"),
    # Privilege changes — the agent must never alter who can do what.
    (r"\bGRANT\b", "GRANT (privilege change) is not permitted"),
    (r"\bREVOKE\b", "REVOKE (privilege change) is not permitted"),
    (r"\b(CREATE|ALTER|DROP)\s+(ROLE|USER|GROUP)\b", "Role/user management is not permitted"),
    # session_replication_role = replica silently disables FK checks & triggers.
    (r"\bsession_replication_role\b", "Altering session_replication_role is not permitted"),
    # Disabling triggers/rules bypasses referential integrity.
    (
        r"\bALTER\s+TABLE\b[\s\S]*?\bDISABLE\s+(TRIGGER|RULE)\b",
        "Disabling triggers/rules is not permitted",
    ),
    # Server-side file & program access primitives (privilege escalation).
    (
        r"\b(lo_import|lo_export|pg_read_server_files|pg_write_server_files|pg_execute_server_program)\b",
        "Server-side file/program access is not permitted",
    ),
    # Extension management can load native code or privileged extensions.
    (r"\b(CREATE|ALTER|DROP)\s+EXTENSION\b", "Extension management is not permitted"),
    # REASSIGN OWNED transfers ownership of every object — privilege change.
    (r"\bREASSIGN\s+OWNED\b", "REASSIGN OWNED is not permitted"),
    # REINDEX SYSTEM/DATABASE takes heavy catalog locks (REINDEX INDEX stays allowed).
    (r"\bREINDEX\s+(SYSTEM|DATABASE)\b", "REINDEX SYSTEM/DATABASE is not permitted"),
    # VACUUM FULL rewrites a table under ACCESS EXCLUSIVE lock. The guarded
    # agent path permits ordinary VACUUM/ANALYZE only.
    (
        r"\bVACUUM\s+FULL\b|\bVACUUM\s*\([^)]*\bFULL\b",
        "VACUUM FULL is not permitted (exclusive-lock table rewrite)",
    ),
    # Row-level-security bypass.
    (r"\bDISABLE\s+ROW\s+LEVEL\s+SECURITY\b", "Disabling row level security is not permitted"),
    # SET UNLOGGED drops crash-durability for a table (silent data-loss risk).
    (r"\bSET\s+UNLOGGED\b", "Setting a table UNLOGGED is not permitted"),
    (
        r"\bNO\s+FORCE\s+ROW\s+LEVEL\s+SECURITY\b",
        "Altering row level security enforcement is not permitted",
    ),
    # Direct mutation of system catalogs — by schema name OR by catalog table name.
    (
        r"\b(INSERT|UPDATE|DELETE|ALTER|DROP|TRUNCATE)\b[\s\S]*?\bpg_catalog\b|\bpg_catalog\b[\s\S]*?\b(INSERT|UPDATE|DELETE|ALTER|DROP|TRUNCATE)\b",
        "Modifications to pg_catalog are blocked",
    ),
    (
        r"\b(INSERT|UPDATE|DELETE|ALTER|DROP|TRUNCATE)\b[\s\S]*?\bpg_(authid|shadow|proc|class|attribute|auth_members|namespace|database|roles|user|policy|rewrite|trigger|largeobject|largeobject_metadata)\b",
        "Direct modification of system catalog tables is not permitted",
    ),
    # Dangerous server-side functions usable from inside a plain SELECT.
    (
        r"\b(pg_read_file|pg_read_binary_file|pg_ls_dir|pg_stat_file|pg_ls_logdir|pg_ls_waldir|pg_ls_tmpdir|pg_ls_archive_statusdir)\s*\(",
        "Server-side file access functions are not permitted",
    ),
    (
        r"\b(lo_import|lo_export|lo_put|lo_from_bytea)\s*\(",
        "Large-object filesystem functions are not permitted",
    ),
    (
        r"\b(dblink|dblink_exec|dblink_connect|dblink_open)\s*\(",
        "dblink (loopback/remote execution) is not permitted",
    ),
    (
        r"\b(pg_background_launch|pg_background_result|pg_background_detach)\s*\(",
        "pg_background (async execution) is not permitted",
    ),
    # set_config writes a GUC the same way SET does. This is the plain spelling; Layer 2 refuses
    # every other one, because ``set_config`` is not on the function allowlist.
    (r"\bset_config\s*\(", "set_config (runtime parameter change) is not permitted"),
    # The xml export functions that take a QUERY STRING execute it server-side, so
    # they are a general-purpose bypass channel for every rule in this module: the
    # forbidden statement rides inside a string literal the parser never inspects
    # as SQL. table_to_xml (which takes a relation name) is caught by the catalog
    # rules above; these take arbitrary SQL and must be blocked outright.
    (
        r"\b(query_to_xml|query_to_xmlschema|query_to_xml_and_xmlschema)\s*\(",
        "query_to_xml (executes an arbitrary query string) is not permitted",
    ),
    # Side-effecting administrative functions callable from a plain SELECT.
    # pg_terminate_backend is intentionally NOT here — it is gated separately.
    (
        r"\b(pg_reload_conf|pg_rotate_logfile|pg_switch_wal|pg_switch_xlog|pg_create_restore_point|pg_promote|pg_log_backend_memory_contexts|pg_drop_replication_slot|pg_create_physical_replication_slot|pg_create_logical_replication_slot|pg_replication_origin_create|pg_replication_origin_drop)\s*\(",
        "Administrative server-state functions are not permitted",
    ),
    # Statistics/forensic-evidence destruction (callable from SELECT).
    (
        r"\b(pg_stat_reset|pg_stat_reset_shared|pg_stat_reset_single_table_counters|pg_stat_reset_single_function_counters|pg_stat_reset_slru|pg_stat_reset_replication_slot|pg_stat_statements_reset)\s*\(",
        "Resetting server statistics is not permitted",
    ),
    # WAL / logical-replication writes from a SELECT.
    (
        r"\b(pg_logical_emit_message|pg_logical_slot_get_changes|pg_logical_slot_get_binary_changes|pg_replication_slot_advance)\s*\(",
        "Logical replication / WAL-write functions are not permitted",
    ),
    # Mass session signalling. pg_cancel_backend has no single-call legitimate use here.
    (r"\bpg_cancel_backend\s*\(", "pg_cancel_backend is not permitted"),
    # Advisory locks can deadlock/DoS other sessions and persist past the call.
    (
        r"\b(pg_advisory_lock|pg_advisory_lock_shared|pg_advisory_xact_lock|pg_advisory_xact_lock_shared|pg_advisory_unlock|pg_advisory_unlock_all|pg_advisory_unlock_shared|pg_try_advisory_lock|pg_try_advisory_xact_lock)\s*\(",
        "Advisory lock functions are not permitted",
    ),
    # Catalog-writing function disguised as a read.
    (
        r"\bpg_import_system_collations\s*\(",
        "pg_import_system_collations (catalog write) is not permitted",
    ),
    # Sleep primitives — pure connection/resource DoS, no diagnostic use.
    (
        r"\b(pg_sleep|pg_sleep_for|pg_sleep_until)\s*\(",
        "pg_sleep (denial of service) is not permitted",
    ),
    # Reading the credential catalogs (password hashes).
    (
        rf"\b({'|'.join(_CREDENTIAL_CATALOGS)})\b",
        "Reading credential catalogs is not permitted",
    ),
    # SHOW ALL / current_setting('all') dumps every GUC — reconnaissance.
    (r"\bSHOW\s+ALL\b", "SHOW ALL (full configuration dump) is not permitted"),
    # Sensitive GUC disclosure via SHOW <name> or current_setting('<name>').
    (
        rf"\bSHOW\s+({_SENSITIVE_SETTING_ALTERNATIVES})\b",
        "Reading sensitive configuration is not permitted",
    ),
    (
        rf"\bcurrent_setting\s*\(\s*'({_SENSITIVE_SETTING_ALTERNATIVES})'",
        "Reading sensitive configuration is not permitted",
    ),
    # CREATE/ALTER FUNCTION|PROCEDURE: a body string can wrap any forbidden statement.
    (
        r"\b(CREATE|ALTER)\s+(OR\s+REPLACE\s+)?(FUNCTION|PROCEDURE)\b",
        "Creating/altering functions or procedures is not permitted",
    ),
    (r"\bSECURITY\s+DEFINER\b", "SECURITY DEFINER is not permitted"),
    # Persistent malicious objects.
    (r"\bCREATE\s+(CONSTRAINT\s+)?TRIGGER\b", "Creating triggers is not permitted"),
    (r"\bCREATE\s+RULE\b", "Creating rewrite rules is not permitted"),
    # This pattern names object types other than INDEX so each gets a specific
    # refusal message. INDEX is absent from the list on purpose, but it is NOT
    # thereby permitted: no allowlist branch admits any DROP, so
    # `DROP INDEX CONCURRENTLY ...` is refused by the statement-shape gate with
    # "DROP is not on the allowlist of permitted statements". Verified.
    #
    # That refusal is deliberate. `create_index` hands back a `rollback_command`
    # so an operator can undo the build, and reversibility is a claim the agent
    # should be able to explain — but dropping an index is itself a destructive
    # DDL action, so it stays a human action outside the agent's reach. Do not
    # "fix" this by allowlisting DROP INDEX; that widens the guarded surface and
    # needs its own decision.
    (
        r"\bDROP\s+(FUNCTION|PROCEDURE|TRIGGER|RULE|VIEW|MATERIALIZED\s+VIEW|SEQUENCE|POLICY|TYPE|DOMAIN|AGGREGATE|OPERATOR|TABLESPACE|FOREIGN\s+TABLE|SERVER|TRIGGER)\b",
        "Dropping this object type is not permitted",
    ),
    # VACUUM/REINDEX FULL against the catalog takes catalog-wide locks.
    (
        r"\bVACUUM\b[\s\S]*\b(FULL)\b[\s\S]*\bpg_catalog\b",
        "VACUUM FULL on system catalogs is not permitted",
    ),
]

# Row-mutating DML verbs. A legitimate targeted write has one of these as its
# statement head; the same verb buried inside a CTE/subquery is an evasion.
_MUTATING_DML = frozenset({"DELETE", "UPDATE", "INSERT", "MERGE"})

# Statement heads that are reads.
_ALLOWED_READ_HEADS: frozenset[str] = frozenset(
    {
        "SELECT",
        "WITH",
        "VALUES",
        "TABLE",
        "SHOW",
    }
)

# Function calls are executable code even when the statement starts with
# SELECT. Keep this list aligned with the fixed diagnostic SQL in tools.py.
# SQL syntax nodes such as CAST, COALESCE, EXTRACT, GREATEST, and NULLIF are
# represented separately by PostgreSQL's AST and do not need entries here.
_ALLOWED_READ_FUNCTIONS: frozenset[str] = frozenset(
    {
        "age",
        "array_agg",
        "array_length",
        "array_to_string",
        # Aurora's own replica view, read-only. It is how reader lag is observed at all:
        # pg_stat_replication is empty on Aurora whether or not a reader exists, because
        # replicas read the same storage volume rather than a WAL stream.
        "aurora_replica_status",
        # Array length, in the same class as array_length above. Needed because
        # cardinality(pg_blocking_pids(pid)) is how "is this session waiting on anything"
        # is asked, and that question is the root-blocker derivation.
        "cardinality",
        # The wall-clock time at the call, not the statement start: the Midweek agent stamps each
        # sample of pg_stat_statements with it. Reads the clock, nothing else.
        "clock_timestamp",
        "count",
        "current_database",
        "current_setting",
        "extract",
        # A column's type name from the catalog (pg_attribute's atttypid and atttypmod). The
        # agent reached for it on the 21 October test event to read a table's shape; it reads
        # only the type catalog.
        "format_type",
        "generate_series",
        # Whether this login may read a relation, asked before a query rather than learned from
        # a permission error. A catalog lookup; it reads no table.
        "has_table_privilege",
        "left",
        "max",
        "min",
        "now",
        "pg_backend_pid",
        "pg_blocking_pids",
        # The horizon questions of a pinned VACUUM: the oldest transaction any snapshot still
        # needs, and whether this session has an ID of its own. The ``_if_assigned`` forms
        # return NULL rather than assign one; ``txid_current`` and ``pg_current_xact_id``,
        # which do assign, stay off the list.
        "pg_current_snapshot",
        "pg_current_wal_lsn",
        "pg_current_xact_id_if_assigned",
        # A column default or constraint decoded from pg_attrdef's adbin, as the Sunday agent
        # reads a table's shape. It decompiles an expression from a catalog row it can read.
        "pg_get_expr",
        "pg_get_indexdef",
        # A role's name from a catalog OID, as the Friday agent reads relation owners
        # (pg_class.relowner). A name lookup; pg_authid stays refused.
        "pg_get_userbyid",
        # A table's index and heap sizes, beside pg_relation_size: both Midweek runs on the
        # 14 October event lost a call reaching for pg_indexes_size. Size reads, like it.
        "pg_indexes_size",
        # How a tool proves its "reader" connection actually reached a replica. Without it a
        # reader probe that silently landed on the writer would report no divergence forever and
        # read as a healthy cluster, which is the most dangerous way for that tool to fail.
        "pg_is_in_recovery",
        # When the server last started: how an investigation rules out a restart. A constant
        # read, like version(); the agent reached for it on the 21 October test event.
        "pg_postmaster_start_time",
        "pg_relation_size",
        "pg_size_pretty",
        "pg_snapshot_xmax",
        "pg_snapshot_xmin",
        "pg_table_size",
        "pg_terminate_backend",
        "pg_total_relation_size",
        "pg_wal_lsn_diff",
        "quote_ident",
        "round",
        "string_agg",
        "txid_current_if_assigned",
        # The older spelling of pg_current_snapshot, which the Sunday agent reads with the
        # prepared-transaction count to date a pinned horizon. Unlike ``txid_current`` it assigns
        # no transaction ID.
        "txid_current_snapshot",
        # A row as one JSON value. The diagnostics Lambda wraps a statement the Data API cannot
        # return (an interval or "char" column) in ``SELECT to_jsonb(q.*)::text FROM (...) AS q``
        # and runs it once more; a pure conversion that reads only the row it is handed.
        "to_jsonb",
        "unnest",
        "version",
        # Pure aggregates, string, numeric, date and conditional functions: they compute over
        # the rows a SELECT already reads and reach nothing else. Diagnostic SQL uses them in
        # nearly every query (totals, averages, a truncated query text), and refusing them
        # spent the agent's tool budget on refusals rather than evidence.
        "abs",
        "avg",
        "bool_and",
        "bool_or",
        "btrim",
        "ceil",
        "ceiling",
        "char_length",
        "coalesce",
        "date_part",
        "date_trunc",
        "floor",
        "greatest",
        "least",
        "length",
        "lower",
        "ltrim",
        "nullif",
        # Normalizes query text from pg_stat_activity (whitespace runs to one space) in the
        # Midweek and Sunday agents' blocker and horizon reads; a pure string rewrite.
        "regexp_replace",
        "replace",
        "right",
        # PostgreSQL parses trim(x) as btrim, and its LEADING and TRAILING forms as ltrim and rtrim.
        "rtrim",
        "split_part",
        "substr",
        "substring",
        "sum",
        "to_char",
        "upper",
    }
)


# Functions on the allowlist that return a row type. A name qualified by their alias reads a
# field of that row, and PostgreSQL has no implicit cast from a row to a number, a name or a
# text, so ``alias.f`` there cannot reach a function of one.
_ROW_RETURNING_FUNCTIONS: frozenset[str] = frozenset({"aurora_replica_status"})

# Scalar functions whose one column, in FROM, takes the item's name: ``g.g`` for
# ``generate_series(1, 3) AS g``. PostgreSQL names the column after a function's single named OUT
# parameter when it has one, and ``alias.alias`` is then a call, not a column. Neither of these
# has one (pg_proc, PostgreSQL 18.6). Any other function item needs a column list, ``AS s(k)``,
# before a name qualified by it passes.
_COLUMN_TAKES_ITEM_NAME: frozenset[str] = frozenset({"generate_series", "unnest"})


class _FunctionCallVisitor(Visitor):
    """Every call in a statement. PostgreSQL runs three spellings as ``f(x)``:

    - ``f(x)``, a ``FuncCall`` node;
    - ``(x).f``, a field step in an expression's indirection, when ``x`` has no such field;
    - ``alias.f``, a column reference, when ``alias`` is a function in FROM that returns a
      scalar: its row is that scalar, and ``f`` is not one of its columns.

    The last two have no ``FuncCall`` node and no ``f(`` in their text, so every rule that
    looked for either missed them. They are collected here from the tree.

    What stands in FROM as a function need not be a call: ``COALESCE(7)``, ``CAST(7 AS int)`` and
    ``CURRENT_USER`` do too, and ``alias.f`` runs on each. So the third spelling is found by the
    name a FROM item answers to, whatever expression it holds, and an item whose name PostgreSQL
    would make up (a non-call, or ``ROWS FROM`` of several functions, with no alias) is
    reported in ``unnamed``."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, ...]] = []
        self.fields: list[str] = []
        self._column_refs: list[tuple[str, ...]] = []
        #: A function in FROM, by the name a column reference can use for it: the columns it
        #: has, and whether every function behind that name returns a row type.
        self._from_functions: dict[str, tuple[set[str], bool]] = {}
        #: True when a function item in FROM has no alias and is not one plain call.
        self.unnamed = False

    def visit_FuncCall(self, ancestors: Any, node: Any) -> None:
        del ancestors
        self.calls.append(tuple(part.sval.lower() for part in node.funcname))

    def visit_A_Indirection(self, ancestors: Any, node: Any) -> None:
        del ancestors
        self.fields.extend(
            step.sval.lower() for step in node.indirection or () if isinstance(step, ast.String)
        )

    def visit_ColumnRef(self, ancestors: Any, node: Any) -> None:
        del ancestors
        names = tuple(part.sval for part in node.fields if isinstance(part, ast.String))
        if len(names) > 1:
            self._column_refs.append(names)

    def visit_RangeFunction(self, ancestors: Any, node: Any) -> None:
        del ancestors
        functions = [item[0] for item in node.functions or ()]
        called = [f.funcname[-1].sval for f in functions if isinstance(f, ast.FuncCall)]
        if node.alias is not None:
            name = node.alias.aliasname
        elif len(functions) == 1 and called:
            name = called[0]
        else:
            self.unnamed = True
            return
        declared = {column.sval for column in (node.alias.colnames if node.alias else None) or ()}
        # With no column list, one function's column takes the item's name, and each of several
        # functions in ROWS FROM names its own column.
        self_named = set(called) & _COLUMN_TAKES_ITEM_NAME
        columns = declared or ({name} if len(functions) == 1 and self_named else self_named)
        if node.ordinality:
            columns.add("ordinality")
        rows = len(called) == len(functions) and all(f in _ROW_RETURNING_FUNCTIONS for f in called)
        # Two items can share a name in different scopes, and this walk does not track scope. A
        # name passes only when every item that answers to the alias has it as a column, or
        # ``s(pg_advisory_lock)`` in one scope would admit ``s.pg_advisory_lock`` in another.
        known, known_rows = self._from_functions.get(name, (columns, True))
        self._from_functions[name] = (known & columns, known_rows and rows)

    def alias_calls(self) -> list[tuple[str, str, list[str]]]:
        """``(reference, name, the alias's columns)`` for each ``alias.name`` where ``alias``
        names a function item in FROM, anywhere in the statement, that does not return a row
        type, and ``name`` is not known to be one of that item's columns."""
        found = []
        for names in self._column_refs:
            columns, rows = self._from_functions.get(names[0], (None, True))
            if columns is None or rows:
                continue
            if len(names) > 2 or names[1] not in columns:
                found.append((".".join(names), names[-1].lower(), sorted(columns)))
        return found


class _LockingClauseVisitor(Visitor):
    """Find ``FOR UPDATE`` / ``FOR NO KEY UPDATE`` / ``FOR SHARE`` / ``FOR KEY SHARE``."""

    def __init__(self) -> None:
        super().__init__()
        self.found = False

    def visit_LockingClause(self, ancestors: Any, node: Any) -> None:
        del ancestors, node
        self.found = True


class _WriteNodeVisitor(Visitor):
    """Find a node that writes or takes row locks wherever it sits in the tree: a modifying
    statement in a CTE or under EXPLAIN ANALYZE, SELECT ... INTO, CREATE TABLE AS, or a
    row-locking clause. A read statement type at the top is not enough on its own."""

    def __init__(self) -> None:
        super().__init__()
        self.found = False

    def _found(self, ancestors: Any, node: Any) -> None:
        del ancestors, node
        self.found = True

    visit_InsertStmt = _found
    visit_UpdateStmt = _found
    visit_DeleteStmt = _found
    visit_MergeStmt = _found
    visit_IntoClause = _found
    visit_CreateTableAsStmt = _found
    visit_LockingClause = _found


def _constant_text(node: Any) -> str | None:
    """The text of a constant string argument, through the casts and collations PostgreSQL
    applies to it: ``('x')``, ``'x'::text``, ``CAST('x' AS name)``. None when it is no constant."""
    while isinstance(node, (ast.TypeCast, ast.CollateClause)):
        node = node.arg
    if isinstance(node, ast.A_Const) and isinstance(node.val, ast.String):
        return str(node.val.sval)
    return None


# ``text`` and ``name`` as PostgreSQL's own types; ``public.text`` is a different type.
_PLAIN_TYPES = {("text",), ("name",), ("pg_catalog", "text"), ("pg_catalog", "name")}


def _plain_setting_name(node: Any) -> str | None:
    """The text of a name given as a plain string: ``'x'``, ``('x')`` or ``'x'::text``. None for
    anything else, so a cast that changes the value at run time (``'x'::varchar(3)`` cuts it)
    or a computed name is not a plain name."""
    if isinstance(node, ast.TypeCast):
        kind = node.typeName
        spelled = tuple(part.sval for part in kind.names)
        if spelled not in _PLAIN_TYPES or kind.typmods or kind.arrayBounds or kind.setof:
            return None
        node = node.arg
    if isinstance(node, ast.A_Const) and isinstance(node.val, ast.String):
        return str(node.val.sval)
    return None


def _is_name_column(node: Any, qualifiers: set[str]) -> bool:
    """True for ``<qualifier>.name``, or for a bare ``name`` when the qualifiers hold ``""``
    because ``pg_settings`` is the only relation in FROM, so no other table's column can answer
    to the bare name."""
    if not isinstance(node, ast.ColumnRef):
        return False
    parts = [part.sval for part in node.fields if isinstance(part, ast.String)]
    if len(parts) != len(node.fields) or parts[-1] != "name":
        return False
    if len(parts) == 1:
        return "" in qualifiers
    return len(parts) == 2 and parts[0] in qualifiers


def _name_term(node: Any, qualifiers: set[str]) -> str | None:
    """``"ok"``, ``"sensitive"`` or ``"unlisted"`` for one ``name = 'x'``, ``name IN ('x', ...)``
    or ``name LIKE 'prefix%'`` term: ``"ok"`` when every literal is a permitted setting,
    ``"sensitive"`` when one is a sensitive setting, ``"unlisted"`` when the shape is right and a
    literal is on neither list; None for any other shape."""
    names = _term_literal_names(node, qualifiers)
    if names is not None:
        if any(_setting_key(name) in _SENSITIVE_SETTINGS for name in names):
            return "sensitive"
        return "ok" if all(_setting_is_listed(name) for name in names) else "unlisted"
    if not isinstance(node, ast.A_Expr) or len(node.name) != 1:
        return None
    left, right = node.lexpr, node.rexpr
    if node.kind == _AEXPR_LIKE and node.name[0].sval == "~~":
        pattern = _plain_setting_name(right) if _is_name_column(left, qualifiers) else None
        in_family = pattern is not None and _setting_key(pattern).startswith(
            _ALLOWED_SETTING_FAMILIES
        )
        return "ok" if in_family else None
    return None


def _term_literal_names(node: Any, qualifiers: set[str]) -> list[str] | None:
    """The literal names of one ``name = 'x'`` or ``name IN ('x', ...)`` term, or None when the
    term has another shape or a name that is not a plain string."""
    if not isinstance(node, ast.A_Expr) or len(node.name) != 1:
        return None
    operator = node.name[0].sval
    left, right = node.lexpr, node.rexpr
    if node.kind == _AEXPR_OP and operator == "=":
        if not _is_name_column(left, qualifiers):
            left, right = right, left
        if not _is_name_column(left, qualifiers):
            return None
        literals = [right]
    elif node.kind == _AEXPR_IN and operator == "=":
        if not _is_name_column(left, qualifiers) or not isinstance(right, tuple):
            return None
        literals = list(right)
    else:
        return None
    names = [_plain_setting_name(literal) for literal in literals]
    if any(name is None for name in names):
        return None
    return [str(name) for name in names]


def _name_restriction(node: Any, qualifiers: set[str]) -> str | None:
    """A term, or an OR of terms, that keeps only rows whose name is a permitted setting.
    ``"sensitive"`` outranks ``"unlisted"``, which outranks ``"ok"``."""
    if isinstance(node, ast.BoolExpr) and node.boolop == _OR_EXPR:
        verdicts = [_name_restriction(arg, qualifiers) for arg in node.args]
        if None in verdicts:
            return None
        for worst in ("sensitive", "unlisted"):
            if worst in verdicts:
                return worst
        return "ok"
    return _name_term(node, qualifiers)


def _unlisted_names(node: Any, qualifiers: set[str]) -> list[str]:
    """The literal names in a restriction that are on neither the permitted nor the sensitive
    list, lower-cased, in the order the statement gives them."""
    if isinstance(node, ast.BoolExpr) and node.boolop == _OR_EXPR:
        return [name for arg in node.args for name in _unlisted_names(arg, qualifiers)]
    names = _term_literal_names(node, qualifiers) or []
    return [_setting_key(n) for n in names if not _setting_is_listed(n)]


def _pg_settings_leaves(item: Any, quals: tuple[Any, ...]) -> list[tuple[Any, tuple[Any, ...]]]:
    """Each ``pg_settings`` in a FROM item, with the join conditions that restrict its rows.

    An ON condition filters ``pg_settings`` only in an inner join, or when it sits on the side an
    outer join null-extends. On the side an outer join preserves, every row stays whatever the
    condition says, so it does not count."""
    if isinstance(item, ast.RangeVar):
        return [(item, quals)] if item.relname.lower() == "pg_settings" else []
    if not isinstance(item, ast.JoinExpr):
        return []
    left, right = quals, quals
    if item.quals is not None:
        kind = item.jointype
        if kind == _JOIN_INNER:
            left, right = (*quals, item.quals), (*quals, item.quals)
        elif kind == _JOIN_LEFT:
            right = (*quals, item.quals)
        elif kind == _JOIN_RIGHT:
            left = (*quals, item.quals)
    return [*_pg_settings_leaves(item.larg, left), *_pg_settings_leaves(item.rarg, right)]


def _filter_conjuncts(select: Any, leaf: Any, quals: tuple[Any, ...]) -> tuple[set[str], list]:
    """The names a column of ``leaf`` answers to, and the ANDed conditions that may restrict it.
    The qualifiers are empty when an alias renames the columns."""
    if leaf.alias is not None and leaf.alias.colnames:
        return set(), []
    qualifiers = {leaf.alias.aliasname if leaf.alias else leaf.relname}
    if len(select.fromClause) == 1 and leaf is select.fromClause[0]:
        qualifiers.add("")
    pending = [select.whereClause, *quals]
    conjuncts = []
    while pending:
        node = pending.pop()
        if isinstance(node, ast.BoolExpr) and node.boolop == _AND_EXPR:
            pending.extend(node.args)
        elif node is not None:
            conjuncts.append(node)
    return qualifiers, conjuncts


def _pg_settings_filter(select: Any, leaf: Any, quals: tuple[Any, ...]) -> str | None:
    """``"ok"`` when the WHERE and the join conditions keep only permitted settings of this
    ``pg_settings``, ``"sensitive"`` when a literal names a sensitive one, ``"unlisted"`` when
    they name only settings on neither list, None when nothing restricts the name. Any condition
    ANDed with a restriction only narrows the rows further."""
    qualifiers, conjuncts = _filter_conjuncts(select, leaf, quals)
    if leaf.alias is not None and leaf.alias.colnames:
        return None
    verdicts = [_name_restriction(c, qualifiers) for c in conjuncts]
    for verdict in ("sensitive", "ok", "unlisted"):
        if verdict in verdicts:
            return verdict
    return None


def _pg_settings_unlisted(select: Any, leaf: Any, quals: tuple[Any, ...]) -> list[str]:
    """The literal names a ``pg_settings`` filter asks for that are on no list."""
    qualifiers, conjuncts = _filter_conjuncts(select, leaf, quals)
    return [name for c in conjuncts for name in _unlisted_names(c, qualifiers)]


class _SensitiveNameVisitor(Visitor):
    """Find what the statement reads of the server's configuration, by the names PostgreSQL
    resolves.

    The text rules in Layer 1 read the statement's spelling, so ``U&"pg\\005fauthid"``,
    ``current_setting(('data_directory'))`` and ``SHOW "data_directory"`` pass them. The
    relation's name comes from the ``RangeVar`` node, the setting's from the argument of
    ``current_setting`` or the name ``SHOW`` carries. ``current_setting`` takes a plain string on
    ``_ALLOWED_SETTINGS`` and nothing else: a name computed at run time (a subquery, ``VALUES``,
    ``COALESCE``, ``lower``) could be any setting, so it is refused with the names it cannot
    be."""

    def __init__(self) -> None:
        super().__init__()
        self.credential = False
        self.setting = False
        self.config_file = False
        self.unlisted_setting = False
        self.unlisted_show = False
        self.pg_settings_unfiltered = False
        self.pg_settings_unlisted: list[str] = []
        self._pg_settings_seen = 0
        self._pg_settings_filtered = 0

    def visit_RangeVar(self, ancestors: Any, node: Any) -> None:
        del ancestors
        name = node.relname.lower()
        self.credential |= name in _CREDENTIAL_CATALOGS
        self.config_file |= name in _CONFIG_FILE_VIEWS
        self._pg_settings_seen += name == "pg_settings"
        self.pg_settings_unfiltered = self._pg_settings_seen > self._pg_settings_filtered

    def visit_SelectStmt(self, ancestors: Any, node: Any) -> None:
        """Count each ``pg_settings`` in this SELECT's FROM as filtered when the WHERE, or an
        ON condition that really filters it, restricts its ``name`` to permitted settings. One in
        a subselect's FROM belongs to that subselect's own SELECT, and any other stays
        unfiltered."""
        del ancestors
        for item in node.fromClause or ():
            for leaf, quals in _pg_settings_leaves(item, ()):
                verdict = _pg_settings_filter(node, leaf, quals)
                self.setting |= verdict == "sensitive"
                self._pg_settings_filtered += verdict == "ok"
                if verdict == "unlisted":
                    self.pg_settings_unlisted += _pg_settings_unlisted(node, leaf, quals)

    def visit_FuncCall(self, ancestors: Any, node: Any) -> None:
        del ancestors
        name = tuple(part.sval.lower() for part in node.funcname)
        if name not in {("current_setting",), ("pg_catalog", "current_setting")}:
            return
        args = node.args or ()
        asked = _constant_text(args[0]) if args else None
        if asked is not None and _setting_key(asked) in _SENSITIVE_SETTINGS:
            self.setting = True
            return
        plain = _plain_setting_name(args[0]) if args else None
        listed = plain is not None and _setting_is_listed(plain)
        if not listed or len(args) > 2 or node.func_variadic:
            self.unlisted_setting = True

    def visit_VariableShowStmt(self, ancestors: Any, node: Any) -> None:
        del ancestors
        name = _setting_key(node.name)
        self.setting |= name in _SENSITIVE_SETTINGS
        self.unlisted_show |= not _setting_is_listed(name)


@functools.lru_cache(maxsize=256)
def _pg_ast(sql: str) -> Any:
    """Parse ``sql`` with the real PostgreSQL grammar; raises on a parse error."""
    return parse_sql(sql)


def _function_calls(sql: str) -> list[tuple[str, ...]]:
    """Every function call in ``sql``, as its lower-cased, resolved name parts.

    Resolution is the parser's, not a text search: a double-quoted identifier
    (``"pg_terminate_backend"``), a Unicode-escaped one (``U&"pg\\005f..."``),
    or a schema-qualified one all come back as the function PostgreSQL would
    actually call. Any check that must recognise a *function* has to go through
    here rather than a regex over the statement text. A name read as a field of
    an expression, ``(x).f``, is included, because PostgreSQL can run it as ``f(x)``.
    """
    survey = _call_survey(sql)
    return [
        *survey.calls,
        *((name,) for name in survey.fields),
        *((name,) for _, name, _ in survey.alias_calls()),
    ]


@functools.lru_cache(maxsize=256)
def _call_survey(sql: str) -> _FunctionCallVisitor:
    """One walk of ``sql``'s tree, holding its calls in each of the three spellings."""
    visitor = _FunctionCallVisitor()
    visitor(_pg_ast(sql))
    return visitor


def _calls_function(sql: str, name: str) -> bool:
    return any(parts and parts[-1] == name for parts in _function_calls(sql))


_PARSER_FAILURE = "SQL could not be parsed by the PostgreSQL safety parser: {exc}"

# The statement types on the allowlist, as PostgreSQL's own grammar names them, and the kind each
# leading keyword promises. sqlparse and PostgreSQL can read one text as two statement types:
# ``EXPLAIN(ANALYZE) SELECT f()`` is an ANALYZE to sqlparse and an EXPLAIN to PostgreSQL. The
# type PostgreSQL gives the statement decides which checks it gets.
_POSTGRES_KIND: dict[type, str] = {
    ast.SelectStmt: "read",
    ast.VariableShowStmt: "show",
    ast.ExplainStmt: "explain",
    ast.VariableSetStmt: "set",
    ast.IndexStmt: "index",
    ast.ReindexStmt: "reindex",
    ast.VacuumStmt: "maintenance",
}
_HEAD_KIND: dict[str, str] = {
    "SELECT": "read",
    "WITH": "read",
    "VALUES": "read",
    "TABLE": "read",
    "SHOW": "show",
    "EXPLAIN": "explain",
    "SET": "set",
    "RESET": "set",
    "CREATE": "index",
    "REINDEX": "reindex",
    "VACUUM": "maintenance",
    "ANALYZE": "maintenance",
}


def _postgres_head(node: Any, kind: str) -> str | None:
    """The leading keyword PostgreSQL's reading of the statement stands for, for the kinds whose
    checks do not depend on sqlparse's keyword tokens; None for SET, CREATE INDEX and REINDEX,
    which are refused when the two parsers disagree."""
    if kind == "maintenance":
        return "VACUUM" if node.is_vacuumcmd else "ANALYZE"
    return {"read": "SELECT", "show": "SHOW", "explain": "EXPLAIN"}.get(kind)


def _walk_or_refuse(visitor: Visitor, tree: Any) -> str | None:
    """Walk ``tree`` with ``visitor``. A walk that raises, such as a rule that reads a field the
    node does not have, is a refusal with the parser-failure reason, never an exception."""
    try:
        visitor(tree)
    except Exception as exc:
        return _PARSER_FAILURE.format(exc=exc)
    return None


def _write_node_block_reason(node: Any) -> str | None:
    """Refuse a read, or an EXPLAIN of one, whose tree writes or locks rows. The rules that read
    sqlparse's tokens give the specific reasons first; this one reads PostgreSQL's tree, so a
    text the two parsers read differently cannot carry a write past them."""
    writes = _WriteNodeVisitor()
    failure = _walk_or_refuse(writes, node)
    if failure:
        return failure
    if writes.found:
        return "A read must not write or lock rows (PostgreSQL finds a writing clause in it)"
    return None


_UNLISTED_SETTING_REASON = (
    "current_setting is permitted only with one of these settings as a plain string, "
    "as in current_setting('max_connections'): "
    + ", ".join(sorted(_ALLOWED_SETTINGS))
    + ", and any name starting with "
    + ", ".join(_ALLOWED_SETTING_FAMILIES)
    + ". Read another setting with SHOW, or ask the owner to add it."
)
_UNLISTED_SHOW_REASON = (
    "SHOW is permitted only with one of these settings: "
    + ", ".join(sorted(_ALLOWED_SETTINGS))
    + ", and any name starting with "
    + ", ".join(_ALLOWED_SETTING_FAMILIES)
    + ". Ask the owner to add another."
)
_PG_SETTINGS_REASON = (
    "pg_settings is permitted only as the single FROM item with a WHERE on name made of "
    "literal names, as in WHERE name IN ('max_connections', 'lock_timeout') or WHERE name LIKE "
    "'autovacuum%', not joined, unfiltered or filtered by a computed name. Permitted: "
    + ", ".join(sorted(_ALLOWED_SETTINGS))
    + ", and any name starting with "
    + ", ".join(_ALLOWED_SETTING_FAMILIES)
    + "."
)


# The refusal echoes at most this many unlisted names, each cut to PostgreSQL's identifier limit,
# so a statement cannot make the message as long as the statement.
_UNLISTED_ECHO_LIMIT = 5
_IDENTIFIER_LIMIT = 63


def _unlisted_pg_settings_reason(unlisted: list[str]) -> str:
    """The refusal for a pg_settings read of the right shape that names settings on no list."""
    distinct = list(dict.fromkeys(unlisted))
    shown = [name[:_IDENTIFIER_LIMIT] for name in distinct[:_UNLISTED_ECHO_LIMIT]]
    if len(distinct) > _UNLISTED_ECHO_LIMIT:
        shown.append(f"and {len(distinct) - _UNLISTED_ECHO_LIMIT} more")
    named = ", ".join(shown)
    return (
        f"pg_settings names settings that are not on the permitted settings list: {named}. "
        "Read only permitted settings, or ask the owner to add one. Permitted: "
        + ", ".join(sorted(_ALLOWED_SETTINGS))
        + ", and any name starting with "
        + ", ".join(_ALLOWED_SETTING_FAMILIES)
        + "."
    )


def _sensitive_name_block_reason(node: Any) -> str | None:
    """Refuse a read of a credential catalog, a configuration file view, a sensitive setting or a
    setting the labs do not read, by the names in the tree."""
    names = _SensitiveNameVisitor()
    try:
        names(node)
    except Exception as exc:
        return _PARSER_FAILURE.format(exc=exc)
    if names.credential:
        return "Reading credential catalogs is not permitted"
    if names.setting:
        return "Reading sensitive configuration is not permitted"
    if names.config_file:
        return "Reading the server's configuration files is not permitted"
    if names.unlisted_setting:
        return _UNLISTED_SETTING_REASON
    if names.unlisted_show:
        return _UNLISTED_SHOW_REASON
    if names.pg_settings_unfiltered:
        if names.pg_settings_unlisted:
            return _unlisted_pg_settings_reason(names.pg_settings_unlisted)
        return _PG_SETTINGS_REASON
    return None


# The ONLY session parameters the agent may SET (session-hygiene settings).
_ALLOWED_SET_PARAMS: frozenset[str] = frozenset(
    {
        "application_name",
        "statement_timeout",
        "lock_timeout",
        "idle_in_transaction_session_timeout",
    }
)

# Timeout SET params whose value must be a positive duration (0 = "no limit",
# which silently disables the DoS protection the SET was there to provide).
_TIMEOUT_SET_PARAMS: frozenset[str] = frozenset(
    {
        "statement_timeout",
        "lock_timeout",
        "idle_in_transaction_session_timeout",
    }
)

# The longest timeout a SET may ask for. It matches the bound the psycopg executor
# applies to every statement it runs, so a larger value could only ever matter if
# a connection were reused across calls, and then it would matter a great deal.
_TIMEOUT_CEILING_MS = 300_000

# A PostgreSQL duration literal as SET accepts it: an integer, optionally with a
# unit. Without a unit the timeout parameters count milliseconds.
_DURATION_RE = re.compile(r"^(?P<amount>\d+)\s*(?P<unit>us|ms|s|min|h|d)?$", re.IGNORECASE)
_DURATION_MS = {"us": 0.001, "ms": 1, "s": 1_000, "min": 60_000, "h": 3_600_000, "d": 86_400_000}

# EXPLAIN option keywords we skip over while locating the explained verb.
_EXPLAIN_OPTION_KEYWORDS: frozenset[str] = frozenset(
    {
        "ANALYZE",
        "VERBOSE",
        "COSTS",
        "BUFFERS",
        "SETTINGS",
        "GENERIC_PLAN",
        "WAL",
        "TIMING",
        "SUMMARY",
        "MEMORY",
        "SERIALIZE",
        "FORMAT",
        "ON",
        "OFF",
        "TRUE",
        "FALSE",
        "TEXT",
        "JSON",
        "YAML",
        "XML",
    }
)

# Verbs that mark the explained statement as a read.
_EXPLAIN_READ_VERBS: frozenset[str] = frozenset(
    {
        "SELECT",
        "VALUES",
        "TABLE",
        "WITH",
    }
)

# Verbs that classify a statement as a read at its head.
_READ_HEADS: frozenset[str] = frozenset({"SELECT", "WITH", "VALUES", "TABLE"})

# Keyword-valued tokens that have no business appearing after the leading verb
# of a read statement (sqlparse types these as plain Keyword).
_BURIED_DANGEROUS_KEYWORDS: frozenset[str] = frozenset(
    {
        "COPY",
        "GRANT",
        "REVOKE",
        "TRUNCATE",
        "VACUUM",
        "REINDEX",
        "CLUSTER",
        "REASSIGN",
        "DO",
        "CALL",
        "EXECUTE",
        "PREPARE",
    }
)

# Comment-stripping regexes (keyword-splitting evasion defense).
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"--[^\n]*")

_TERMINATE_ANY_RE = re.compile(r"\bpg_terminate_backend\s*\(", re.IGNORECASE)

# The identity-bound form, permitted as one exact template and nothing more general.
#
# A bare literal pid is reusable: between the moment an action is authorised and the moment it runs,
# the backend holding that pid can be a different session, and the bare form cannot tell. This shape
# re-asserts inside the destructive statement that the backend still carries the approved application
# identity, role, state and wait event, and the exact backend/transaction incarnation observed at
# preflight. A recycled pid or a backend that began another transaction matches no row.
#
# Every predicate is required, in this order, with literal values only. The whole statement must
# match the template. The `FROM pg_stat_activity` form that would normally be a mass-kill vector is
# safe here precisely because the WHERE pins one PID and re-asserts its identity and incarnation.
_TERMINATE_IDENTITY_RE = re.compile(
    r"^\s*SELECT\s+pg_terminate_backend\s*\(\s*pid\s*\)\s+"
    r"FROM\s+pg_stat_activity\s+"
    r"WHERE\s+pid\s*=\s*\d+\s+"
    r"AND\s+application_name\s*=\s*'[A-Za-z0-9_:.\-]{1,120}'\s+"
    r"AND\s+usename\s*=\s*'[A-Za-z0-9_:.\-]{1,120}'\s+"
    r"AND\s+state\s*=\s*'(?P<state>[A-Za-z ()]{1,40})'\s+"
    r"AND\s+wait_event_type\s*=\s*'(?P<wait_type>[A-Za-z]{1,30})'\s+"
    r"AND\s+wait_event\s*=\s*'(?P<wait_event>[A-Za-z]{1,40})'\s+"
    r"AND\s+backend_start\s*=\s*TIMESTAMPTZ\s*'"
    r"(?P<backend_start>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"
    r"(?:\.\d{1,6})?[+-]\d{2}(?::?\d{2})?)'\s+"
    r"AND\s+xact_start\s*=\s*TIMESTAMPTZ\s*'"
    r"(?P<xact_start>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"
    r"(?:\.\d{1,6})?[+-]\d{2}(?::?\d{2})?)'\s+"
    r"AND\s+backend_xid::text\s*=\s*'(?P<backend_xid>\d{1,20})'\s+"
    r"AND\s+state_change\s*=\s*TIMESTAMPTZ\s*'"
    r"(?P<state_change>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"
    r"(?:\.\d{1,6})?[+-]\d{2}(?::?\d{2})?)'\s*;?\s*$",
    re.IGNORECASE,
)

# A system-catalog object reference: pg_* or information_schema.
_CATALOG_TARGET_RE = re.compile(
    r"\b(pg_catalog\.|information_schema\.)?(pg_[a-z_]+|information_schema)\b",
    re.IGNORECASE,
)


def _comment_stripped_variants(sql: str) -> list[str]:
    """Return comment-stripped variants of ``sql`` for regex matching.

    A block comment can be abused two opposite ways: to SPLIT a keyword that
    should stay one token (``DR/**/OP TABLE`` → collapse-to-empty rejoins it),
    or to SPLIT two keywords that must stay separate (``ALTER/**/TABLE`` →
    collapse-to-space keeps the anchor working). We can't satisfy both with one
    collapse mode, so we emit BOTH variants and run every pattern against each.
    """
    variants = []
    empty = _LINE_COMMENT_RE.sub(" ", _BLOCK_COMMENT_RE.sub("", sql))
    spaced = _LINE_COMMENT_RE.sub(" ", _BLOCK_COMMENT_RE.sub(" ", sql))
    for v in (empty, spaced):
        if v != sql and v not in variants:
            variants.append(v)
    return variants


def _concat_folded_variant(sql: str) -> str | None:
    """Fold SQL string concatenation so literal-matching patterns still anchor.

    Several ``BLOCKED_PATTERNS`` rules key on a *string literal* — the GUC name in
    ``current_setting('data_directory')``, for example. PostgreSQL builds the same
    literal from ``'data_' || 'directory'``, which those regexes never match. We
    splice adjacent literals joined by ``||`` back into one, so the rule sees the
    value the server will actually receive.

    This closes the single-expression case. It is a mitigation, not a proof:
    a literal assembled at run time (``chr(100) || ...``, a column value, a
    ``format()`` call) cannot be resolved without evaluating SQL, so Layer 1 is
    inherently best-effort against a determined encoder. The default-deny
    allowlist in Layer 2 — which judges statement *shape*, not string contents —
    is what actually bounds the damage.
    """
    folded = re.sub(r"'\s*\|\|\s*'", "", sql)
    return folded if folded != sql else None


#: The longest statement read. Layer 1 scans a statement once for every keyword in it, so its
#: time grows with the square of the length (a 96,009-character statement took 14 s). The
#: longest statement the agent has sent is 569 characters; a diagnostic read never needs more
#: than a few thousand.
_MAX_SQL_CHARS = 10_000


# Control characters no statement needs. The parser reads a C string, so a NUL ends the text it
# sees and hides the rest from every parse-tree check; the others are not SQL either. Tab, line
# feed, vertical tab, form feed and carriage return are white space and stay.
_CONTROL_CHARACTER_RE = re.compile(r"[\x00-\x08\x0e-\x1f\x7f]")


def _control_character_reason(sql: str) -> str | None:
    """A plain refusal when ``sql`` holds a control character, else ``None``."""
    found = _CONTROL_CHARACTER_RE.search(sql)
    if found is None:
        return None
    return (
        f"The statement holds a control character (U+{ord(found.group()):04X}), which no "
        "statement needs and which the safety parser cannot read past; remove it and send the "
        "statement again"
    )


def block_reason(sql: str) -> str | None:
    """Return a reason-string if ``sql`` must be blocked, else ``None``.

    This is the single public entry point for the safety decision. It runs the
    denylist front pass (for specific messages) then the default-deny allowlist
    (the authority) against the raw SQL and its comment-stripped variants.
    """
    if not sql:
        return None
    control = _control_character_reason(sql)
    if control:
        return control
    if not sql.strip():
        return None
    if len(sql) > _MAX_SQL_CHARS:
        return (
            f"A statement longer than {_MAX_SQL_CHARS:,} characters is not permitted; "
            "ask for less in one read, or split the question into shorter ones"
        )

    variants = [sql, *_comment_stripped_variants(sql)]

    # Fold concatenated string literals in every variant so denylist rules that
    # match on a literal value still fire when it was assembled with ``||``.
    for variant in list(variants):
        folded = _concat_folded_variant(variant)
        if folded and folded not in variants:
            variants.append(folded)

    # Layer 1 — denylist front pass.
    for variant in variants:
        for pattern, reason in BLOCKED_PATTERNS:
            if re.search(pattern, variant, re.IGNORECASE):
                return reason

    # Layer 2 — default-deny allowlist (the authority). Block if ANY variant is
    # denied: a comment splitting a verb parses benign on the raw string but to
    # the real forbidden head once collapsed. Stripping comments never turns a
    # legitimate read into a non-read, so this can't over-block.
    for variant in variants:
        denied = _allowlist_check(variant)
        if denied:
            return denied
    return None


def is_allowed(sql: str) -> bool:
    """True iff ``sql`` is permitted by the allowlist (convenience wrapper)."""
    return block_reason(sql) is None


# =============================================================================
# Layer 2 — default-deny allowlist (the authoritative parser-level check)
# =============================================================================


def _allowlist_check(sql: str) -> str | None:
    """Parse ``sql`` and permit it only if EVERY statement matches a known-safe
    shape. Returns a reason string when blocked, else ``None``.

    Permitted shapes:
      - Reads: SELECT / WITH (read-only CTE) / VALUES / TABLE / SHOW
      - EXPLAIN (without ANALYZE, or ANALYZE only of a read)
      - The four session-hygiene SETs (and RESET of the same)
      - CREATE INDEX [CONCURRENTLY] / REINDEX INDEX
      - VACUUM / ANALYZE
      - Identity- and transaction-bound pg_terminate_backend against one pg_stat_activity row
    """
    try:
        parsed = sqlparse.parse(sql)
    except Exception as exc:
        return f"SQL could not be parsed for safety check: {exc}"

    statements = [s for s in parsed if (s.value or "").strip().strip(";").strip()]
    if not statements:
        return None

    # Our execution path runs one statement at a time. More than one real
    # statement is rejected outright — this kills "SELECT 1; DROP TRIGGER ..."
    # benign-leader smuggling.
    if len(statements) > 1:
        return "Batching multiple statements in one call is not permitted"

    stmt = statements[0]

    locking = _locking_clause_block_reason(stmt)
    if locking:
        return locking

    buried = _buried_mutation_reason(stmt)
    if buried:
        return buried

    term = _terminate_backend_block_reason(stmt)
    if term:
        return term

    return _statement_allowed_reason(stmt)


def _locking_clause_block_reason(stmt: Statement) -> str | None:
    """Block row-locking reads anywhere in a read-led statement.

    ``SELECT ... FOR SHARE`` reads nothing a plain SELECT would not, but it holds
    a row lock on every row it touches until the transaction ends. Under the
    executor's 300 s statement bound, one wide unindexed scan can block writers
    across a whole table, which is the opposite of a non-blocking diagnostic.
    The clause can sit in a CTE or a subquery, so this walks the parsed tree
    rather than the leading keywords. Only read-led statements are inspected: a
    statement the parser rejects here is left to the later checks, which fail
    closed for every read shape.
    """
    tokens = _leading_keyword_tokens(stmt, limit=1)
    if not tokens or tokens[0] not in (*_ALLOWED_READ_HEADS, "EXPLAIN"):
        return None
    try:
        tree = _pg_ast(stmt.value or "")
    except Exception:
        return None
    visitor = _LockingClauseVisitor()
    failure = _walk_or_refuse(visitor, tree)
    if failure:
        return failure
    if visitor.found:
        return (
            "Row-locking reads (FOR UPDATE, FOR NO KEY UPDATE, FOR SHARE, FOR KEY SHARE) "
            "are not permitted; a diagnostic read must not hold row locks"
        )
    return None


def _terminate_backend_block_reason(stmt: Statement) -> str | None:
    """Allow only the identity- and transaction-bound termination template.

    A bare PID is reusable and therefore never sufficient authority. The one
    permitted shape pins one current row and re-asserts the approved semantic
    identity, role, safe wait state, and exact transaction incarnation.
    """
    text = stmt.value or ""
    # Recognise the function through the parser, not the text. The regex alone
    # was bypassed by quoting the name (``"pg_terminate_backend"(pid)``), which
    # put a quote between the name and the parenthesis the pattern anchored on
    # while still resolving, in PostgreSQL, to the very same function. A
    # statement the parser rejects cannot run either, so that fails closed.
    try:
        calls_terminate = _calls_function(text, "pg_terminate_backend")
    except Exception as exc:
        return _PARSER_FAILURE.format(exc=exc)
    if not calls_terminate and not _TERMINATE_ANY_RE.search(text):
        return None
    identity_match = _TERMINATE_IDENTITY_RE.fullmatch(text)
    identity_is_exact = identity_match is not None and (
        identity_match.group("state") == "idle in transaction"
        and identity_match.group("wait_type") == "Client"
        and identity_match.group("wait_event") == "ClientRead"
    )
    if identity_is_exact:
        return None
    return (
        "pg_terminate_backend is only permitted as the identity-bound template "
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid = <literal> "
        "AND application_name = '<literal>' AND usename = '<literal>' "
        "AND state = 'idle in transaction' AND wait_event_type = 'Client' "
        "AND wait_event = 'ClientRead', followed by the exact backend_start, xact_start, "
        "backend_xid, and state_change predicates"
    )


def _postgres_reading(stmt: Statement, tokens: list[str]) -> tuple[Any, str] | str:
    """The statement as PostgreSQL parses it, with the leading keyword its type stands for.

    Returns a refusal instead when the text is no single statement on the allowlist, or when
    sqlparse and PostgreSQL disagree about a statement whose checks read sqlparse's tokens.
    """
    if not tokens:
        return "Statement type is not on the allowlist"
    head = tokens[0]
    try:
        statements = _pg_ast(stmt.value or "")
    except Exception as exc:
        return _PARSER_FAILURE.format(exc=exc)
    if len(statements) != 1:
        # sqlparse reads a backslash before a quote as an escape and PostgreSQL does not, so
        # ``SELECT 'a\'; DELETE FROM orders; SELECT 'b'`` is one string to the first and three
        # statements to the second. PostgreSQL's count is the one that runs.
        return "Batching multiple statements in one call is not permitted"
    node = statements[0].stmt
    kind = _POSTGRES_KIND.get(type(node))
    if kind is None:
        return f"{head} is not on the allowlist of permitted statements"
    if _HEAD_KIND.get(head) == kind:
        return node, head
    # The two parsers disagree, as on EXPLAIN(ANALYZE) or ANALYZE(VERBOSE) with no space, where
    # the options hide the verb from sqlparse. PostgreSQL's reading is the statement.
    postgres_head = _postgres_head(node, kind)
    if postgres_head is None:
        return (
            f"This statement begins with {head}, but PostgreSQL reads it as "
            f"{type(node).__name__}; not permitted"
        )
    return node, postgres_head


def _statement_allowed_reason(stmt: Statement) -> str | None:
    """Return ``None`` if the single statement matches an allowed shape, else a
    block reason. The per-statement allowlist matcher."""
    tokens = _leading_keyword_tokens(stmt, limit=4)
    reading = _postgres_reading(stmt, tokens)
    if isinstance(reading, str):
        return reading
    node, head = reading

    if head in _ALLOWED_READ_HEADS:
        # A read head is not enough: SELECT ... INTO creates a table, so it is DDL
        # wearing a read verb. Screen for it before granting the read pass.
        return (
            _select_into_block_reason(stmt)
            or _read_function_block_reason(stmt)
            or _write_node_block_reason(node)
            or _sensitive_name_block_reason(node)
        )
    if head == "EXPLAIN":
        return _explain_statement_reason(stmt, node)
    if head in ("SET", "RESET"):
        return _set_allowed_reason(stmt, tokens) or _set_node_reason(node)
    if head == "CREATE":
        return _create_index_reason(stmt, node, tokens)
    if head == "REINDEX":
        return _reindex_reason(stmt, node, tokens)
    if head in ("VACUUM", "ANALYZE"):
        return _catalog_target_block_reason(stmt, node, head) or _maintenance_form_reason(node)
    return f"{head} is not on the allowlist of permitted statements"


def _explain_statement_reason(stmt: Statement, node: Any) -> str | None:
    """EXPLAIN takes only a read. EXPLAIN ANALYZE runs its statement, so a write, a row lock or
    SELECT ... INTO under it is refused like the statement itself."""
    if not isinstance(node.query, ast.SelectStmt):
        return "EXPLAIN is only permitted on read statements"
    return (
        _explain_allowed_reason(stmt)
        or _select_into_block_reason(stmt)
        or _read_function_block_reason(stmt)
        or _write_node_block_reason(node)
        or _sensitive_name_block_reason(node)
    )


def _reindex_reason(stmt: Statement, node: Any, tokens: list[str]) -> str | None:
    """REINDEX INDEX is the only REINDEX form allowed."""
    nxt = tokens[1] if len(tokens) > 1 else ""
    if nxt not in ("INDEX", "CONCURRENTLY"):
        return "Only REINDEX INDEX is permitted (REINDEX SYSTEM/DATABASE/SCHEMA is blocked)"
    return _catalog_target_block_reason(stmt, node, "REINDEX") or _maintenance_form_reason(node)


def _create_index_reason(stmt: Statement, node: Any, tokens: list[str]) -> str | None:
    """CREATE [UNIQUE] INDEX [CONCURRENTLY] ... is the only CREATE form allowed."""
    rest = [t for t in tokens[1:] if t != "UNIQUE"]
    if not (rest and rest[0] == "INDEX"):
        return "Only CREATE INDEX is permitted (statement type not on the allowlist)"
    # Functional/expression indexes EXECUTE an expression at build time, and
    # an index on a catalog relation is never a workshop remediation.
    return (
        _catalog_target_block_reason(stmt, node, "CREATE INDEX")
        or _maintenance_form_reason(node)
        or _index_expression_block_reason(stmt)
    )


def _select_into_block_reason(stmt: Statement) -> str | None:
    """Block ``SELECT ... INTO`` — a table-creating statement with a read head.

    ``SELECT * INTO newtab FROM t`` is PostgreSQL's older spelling of
    ``CREATE TABLE newtab AS SELECT * FROM t``: it creates a relation. sqlparse
    types the head as ``Keyword.DML SELECT``, so without this check it matches
    ``_ALLOWED_READ_HEADS`` and passes as a read. The ``INTO TEMP`` / ``INTO
    UNLOGGED`` variants are the same statement with different persistence, and
    ``SET UNLOGGED`` is already denylisted, so allowing them here would be
    inconsistent.

    ``INSERT INTO`` is unaffected: its head is ``INSERT``, which never reaches
    the read branch.
    """
    for token in stmt.flatten():
        if token.is_whitespace or token.ttype in sqlparse.tokens.Comment:
            continue
        if token.ttype in (Keyword, DML, DDL) and (token.value or "").upper() == "INTO":
            return (
                "SELECT ... INTO creates a table and is not permitted "
                "(use a plain SELECT; table creation is off the allowlist)"
            )
    return None


def _read_function_block_reason(stmt: Statement) -> str | None:
    """Reject SELECT-time code execution outside the diagnostic built-in set."""
    try:
        survey = _call_survey(stmt.value or "")
    except Exception as exc:
        return _PARSER_FAILURE.format(exc=exc)

    for parts in survey.calls:
        refused = _call_block_reason(parts)
        if refused:
            return refused
    for name in survey.fields:
        return (
            f"{name} is read as a field of an expression, (expression).{name}, which "
            f"PostgreSQL can run as the function {name}(expression); "
            f"call a function as {name}(...) and name a column as alias.column"
        )
    if survey.unnamed:
        return (
            "A function item in FROM that is not one plain call (COALESCE, CAST, ROWS FROM of "
            "several functions) needs an alias, so the names it answers to can be checked"
        )
    for reference, name, columns in survey.alias_calls():
        alias = reference.split(".", 1)[0]
        own = ", ".join(f"{alias}.{column}" for column in columns)
        known = (
            f"this check knows only {own} there"
            if columns
            else f"give each item in FROM its own alias and name its columns, as in AS {alias}(k)"
        )
        return (
            f"{reference}: {alias} names a function in FROM, and PostgreSQL runs a name "
            f"qualified by it that is not one of its columns as a function, here {name}; {known}"
        )
    return None


def _call_block_reason(parts: tuple[str, ...]) -> str | None:
    """Why the call named by ``parts`` is not a diagnostic built-in, or None when it is one."""
    if not parts:
        return "Could not determine a called function; not permitted"
    if len(parts) > 1 and parts[:-1] != ("pg_catalog",):
        return (
            f"Function {'.'.join(parts)} is not permitted; "
            "only unqualified or pg_catalog diagnostic functions are allowed"
        )
    if parts[-1] not in _ALLOWED_READ_FUNCTIONS:
        return f"Function {'.'.join(parts)} is not on the diagnostic function allowlist"
    return None


# ``U&"`` opens a Unicode-escaped identifier and ``U&'`` a Unicode-escaped string. The check reads
# the text, comments and string bodies included, because the parser's own scanner is not exposed.
# It refuses a superset of what the scanner's UIDENT and USCONST tokens covered, never less.
_UNICODE_ESCAPE_OPENER = re.compile(r"u&[\"']", re.IGNORECASE | re.ASCII)


def _maintenance_targets(node: Any) -> list[Any]:
    """The relations a VACUUM, ANALYZE, REINDEX or CREATE INDEX statement names, as the
    ``RangeVar`` nodes PostgreSQL resolved: the names, with any quoting or escape undone."""
    if isinstance(node, ast.VacuumStmt):
        return [item.relation for item in node.rels or () if item.relation is not None]
    return [node.relation] if node.relation is not None else []


def _names_a_catalog(target: Any) -> bool:
    """True when the relation is in a system schema or carries the ``pg_`` prefix PostgreSQL
    reserves for its own objects."""
    schema = (target.schemaname or "").lower()
    return (
        target.relname.lower().startswith("pg_")
        or schema.startswith("pg_")
        or schema == "information_schema"
        or target.relname.lower() == "information_schema"
    )


def _maintenance_form_reason(node: Any) -> str | None:
    """Refuse the forms of VACUUM, REINDEX and CREATE INDEX that rewrite, sweep or execute, read
    from PostgreSQL's tree.

    PostgreSQL nests block comments and sqlparse does not, so ``VACUUM /*/**/ t --*/ FULL t`` is a
    plain VACUUM to the token rules and the regexes and a table rewrite to the server."""
    if isinstance(node, ast.VacuumStmt):
        if any(option.defname == "full" for option in node.options or ()):
            return "VACUUM FULL is not permitted (exclusive-lock table rewrite)"
    elif isinstance(node, ast.ReindexStmt):
        if node.kind != "REINDEX_OBJECT_INDEX":
            return "Only REINDEX INDEX is permitted (REINDEX SYSTEM/DATABASE/SCHEMA is blocked)"
    elif isinstance(node, ast.IndexStmt):
        if node.whereClause is not None:
            return "Partial indexes are not permitted (predicate execution)"
        columns = (*(node.indexParams or ()), *(node.indexIncludingParams or ()))
        if any(column.expr is not None for column in columns):
            return "Functional/expression indexes are not permitted (build-time code execution)"
    return None


def _catalog_target_block_reason(stmt: Statement, node: Any, verb: str) -> str | None:
    """Refuse VACUUM, ANALYZE, REINDEX and CREATE INDEX on a system-catalog object, and any of
    them that spells an identifier or string with a Unicode escape.

    The target is read from PostgreSQL's tree, so quoting, case and a schema qualifier cannot
    hide a catalog. A Unicode escape (``U&"pg\\005fauthid"``) is refused outright, wherever
    ``U&"`` or ``U&'`` appears in the text, because no maintenance statement the labs run needs
    one and it is the one spelling a reader of the text cannot resolve."""
    if _UNICODE_ESCAPE_OPENER.search(stmt.value or ""):
        return f"Unicode-escaped identifiers and strings (U&) are not permitted in {verb}"
    targets = _maintenance_targets(node)
    if isinstance(node, ast.VacuumStmt) and not targets:
        return (
            f"{verb} needs an explicit table: with none it runs over every table, the system "
            "catalogs included"
        )
    if any(_names_a_catalog(target) for target in targets):
        return f"{verb} on system catalogs is not permitted"
    return None


def _index_expression_block_reason(stmt: Statement) -> str | None:
    """Block functional/expression indexes (build-time code execution).

    A plain index lists bare column names: ``... ON t (a, b)``. An expression
    index wraps an expression in an extra parenthesis and/or calls a function:
    ``... ON t ((lower(a)))``. We detect a function call or nested expression
    inside the index definition's parenthesised column list.
    """
    from sqlparse.tokens import Name, Punctuation

    seen_on = False
    depth = 0
    prev_name_at_depth = None
    for token in stmt.flatten():
        if token.is_whitespace or token.ttype in sqlparse.tokens.Comment:
            continue
        up = (token.value or "").upper()
        if not seen_on:
            if up == "ON":
                seen_on = True
            continue
        if up == "WHERE":
            return "Partial indexes are not permitted (predicate execution)"
        if token.ttype is Punctuation and token.value == "(":
            if prev_name_at_depth is not None:
                return "Functional/expression indexes are not permitted (build-time code execution)"
            if depth >= 1:
                return "Functional/expression indexes are not permitted (build-time code execution)"
            depth += 1
            prev_name_at_depth = None
            continue
        if token.ttype is Punctuation and token.value == ")":
            depth = max(0, depth - 1)
            prev_name_at_depth = None
            continue
        if token.ttype is Name and depth >= 1:
            prev_name_at_depth = depth
            continue
        prev_name_at_depth = None
    return None


def _explain_allowed_reason(stmt: Statement) -> str | None:
    """EXPLAIN is safe only if it does not EXECUTE a mutation. EXPLAIN ANALYZE
    actually runs the statement, so we require the explained verb to be a read
    in all cases. We walk flattened tokens so parenthesised options
    (``EXPLAIN (ANALYZE) UPDATE ...``) can't hide the explained verb.
    """
    seen_explain = False
    for token in stmt.flatten():
        if token.is_whitespace or token.ttype in sqlparse.tokens.Comment:
            continue
        up = (token.value or "").upper()
        if not seen_explain:
            if up == "EXPLAIN":
                seen_explain = True
            continue
        if up in _EXPLAIN_OPTION_KEYWORDS:
            continue
        if token.ttype in (
            sqlparse.tokens.Punctuation,
            sqlparse.tokens.Number,
            sqlparse.tokens.Number.Integer,
        ):
            continue
        if str(token.ttype).startswith("Token.Literal"):
            continue
        if up in _EXPLAIN_READ_VERBS:
            return None
        return "EXPLAIN is only permitted on read statements"
    return None


def _set_allowed_reason(stmt: Statement, tokens: list[str]) -> str | None:
    """Permit SET/RESET only for the four session-hygiene parameters, and only
    with safe literal values."""
    param = _set_parameter_name(stmt)
    if param is None:
        return "Could not determine SET parameter; not permitted"
    plow = param.lower()
    if plow not in _ALLOWED_SET_PARAMS:
        return f"SET {param} is not permitted (only session-hygiene timeouts are allowed)"

    text = stmt.value or ""
    # The value must be a simple literal — never a subquery or expression.
    value = None
    if "=" in text:
        value = text.split("=", 1)[1]
    else:
        m = re.search(r"\bTO\b", text, re.IGNORECASE)
        if m:
            value = text[m.end() :]
    # RESET, or SET ... TO DEFAULT, reverts a timeout to its server default, which
    # is 0 (disabled) unless a parameter group says otherwise: the same loss of
    # DoS protection as an explicit 0, spelled differently.
    if plow in _TIMEOUT_SET_PARAMS and (
        value is None or value.strip().rstrip(";").strip().upper() == "DEFAULT"
    ):
        return f"Resetting {param} to its default (which may disable the timeout) is not permitted"
    if value is not None:
        if "(" in value or re.search(r"\bSELECT\b|\bFROM\b", value, re.IGNORECASE):
            return f"SET {param} value must be a simple literal"
        # Escape-string / newline injection into application_name (log forging).
        if re.search(r"\bE'", value) or any(c in value for c in ("\n", "\r", "\x00")):
            return f"SET {param} value contains illegal characters"
        # Timeout params: 0 means "disabled", removing DoS protection.
        if plow in _TIMEOUT_SET_PARAMS:
            literal = value.strip().rstrip(";").strip().strip("'").strip()
            if re.search(r"(?<![\d])0+\s*(ms|s|min)?\s*'?\s*$", literal):
                return f"SET {param} = 0 (disables the timeout) is not permitted"
            if _timeout_milliseconds(literal) > _TIMEOUT_CEILING_MS:
                return (
                    f"SET {param} above {_TIMEOUT_CEILING_MS // 1000}s is not permitted "
                    "(the executor bounds every statement at that limit)"
                )
    return None


def _set_node_reason(node: Any) -> str | None:
    """The SET rules again on what PostgreSQL's tree says is set, whatever a comment hides from
    ``_set_allowed_reason``. A timeout needs a whole duration from 1 ms to the ceiling: PostgreSQL
    rounds ``'0h'`` or ``'400us'`` to 0, which disables it."""
    name = (node.name or "").lower()
    if name not in _ALLOWED_SET_PARAMS:
        return f"SET {name or 'ALL'} is not permitted (only session-hygiene timeouts are allowed)"
    if name not in _TIMEOUT_SET_PARAMS:
        return None
    values: tuple[Any, ...] = node.args or ()
    constant = values[0] if len(values) == 1 else None
    value = constant.val if isinstance(constant, ast.A_Const) else None
    if isinstance(value, ast.Integer):
        literal = str(value.ival)
    else:
        literal = str(value.sval).strip() if isinstance(value, ast.String) else ""
    if not 1 <= _timeout_milliseconds(literal) <= _TIMEOUT_CEILING_MS:
        return (
            f"SET {name} needs a whole duration from 1ms to {_TIMEOUT_CEILING_MS // 1000}s, "
            "such as '5s' (0 disables the timeout)"
        )
    return None


def _timeout_milliseconds(literal: str) -> float:
    """Milliseconds for a duration literal, or 0 for a shape SET would reject."""
    match = _DURATION_RE.fullmatch(literal)
    if not match:
        return 0.0
    unit = (match.group("unit") or "ms").lower()
    return int(match.group("amount")) * _DURATION_MS[unit]


def _set_parameter_name(stmt: Statement) -> str | None:
    """Extract the parameter name from a SET/RESET statement."""
    from sqlparse.tokens import Keyword as KW
    from sqlparse.tokens import Name

    skip = {"SET", "RESET", "SESSION", "LOCAL"}
    for token in stmt.flatten():
        if token.is_whitespace or token.ttype in sqlparse.tokens.Comment:
            continue
        up = (token.value or "").upper()
        if up in skip:
            continue
        if token.ttype is Name or token.ttype in (KW, Keyword):
            return str(token.value).strip().strip('"')
        return str(token.value).strip().strip('"')
    return None


def _buried_mutation_reason(stmt: Statement) -> str | None:
    """Detect a row-mutating verb hidden inside a read-led statement.

    Returns a reason if the statement leads with a read (SELECT / CTE) yet
    contains a DELETE/UPDATE/INSERT/MERGE or a DDL verb as a real keyword token
    — i.e. a data-modifying CTE or DML-in-subquery.
    """
    from sqlparse.tokens import CTE

    first_verb = None
    leads_with_cte = False
    has_buried_mutation = False
    has_buried_ddl = False

    for token in stmt.flatten():
        ttype = token.ttype
        if ttype is None or token.is_whitespace:
            continue
        if ttype in sqlparse.tokens.Comment:
            continue

        is_cte = ttype is CTE or ttype is Keyword.CTE
        is_dml = ttype is DML or ttype is Keyword.DML
        is_ddl = ttype is DDL or ttype is Keyword.DDL

        if first_verb is None:
            if is_cte:
                leads_with_cte = True
                first_verb = "WITH"
                continue
            if is_dml or is_ddl:
                first_verb = token.value.upper()
                continue
            continue

        val = token.value.upper()
        if is_dml and val in _MUTATING_DML:
            has_buried_mutation = True
        elif is_ddl and val in ("DROP", "TRUNCATE", "CREATE", "ALTER"):
            has_buried_ddl = True
        elif val in _BURIED_DANGEROUS_KEYWORDS:
            has_buried_ddl = True

    leads_with_read = leads_with_cte or (first_verb in _READ_HEADS)
    if leads_with_read and (has_buried_mutation or has_buried_ddl):
        kind = "data-modifying CTE" if leads_with_cte else "DML in a subquery"
        return f"Disguised mutation ({kind}) is not permitted"
    return None


def _leading_keyword_tokens(stmt: Statement, limit: int = 3) -> list[str]:
    """Return the first ``limit`` uppercased tokens that classify the statement
    type, skipping whitespace and comments.

    sqlparse tokenises object-name keywords like PUBLICATION / SUBSCRIPTION as
    Name (not Keyword), so we also accept the Name token that immediately
    follows a DDL verb — letting us identify ``CREATE PUBLICATION`` etc.
    """
    from sqlparse.tokens import Name

    out: list[str] = []
    saw_ddl = False
    for token in stmt.flatten():
        if token.is_whitespace:
            continue
        if token.ttype in sqlparse.tokens.Comment:
            continue
        if token.ttype in (Keyword, DDL, DML, Keyword.DDL, Keyword.DML, Keyword.DCL, Keyword.CTE):
            out.append(token.value.upper())
            if token.ttype in (DDL, Keyword.DDL):
                saw_ddl = True
            if len(out) >= limit:
                break
        elif saw_ddl and token.ttype is Name and len(out) < 2:
            out.append(token.value.upper())
            if len(out) >= limit:
                break
        elif out:
            break
    return out


# ---------------------------------------------------------------------------
# Advisory (read-only) mode
# ---------------------------------------------------------------------------
#
# The allowlist above is the *executor's* chokepoint, and it has to permit the
# handful of mutating shapes the workshop's Executor runs after a human
# approves them: VACUUM/ANALYZE, CREATE INDEX/REINDEX INDEX, and the
# identity- and transaction-bound pg_terminate_backend template.
#
# The read-only DBA specialist must not be able to reach any of them. Until now
# that was true only because its tool inventory happened not to expose them,
# which is a property of an inventory rather than a guarantee: add one raw-SQL
# tool and an advisory agent could terminate a backend. This makes it
# structural.
#
# Judge the PostgreSQL statement shape, never its first raw characters: a comment before
# VACUUM or SET must not turn maintenance into a read. EXPLAIN (ANALYZE) SELECT is still
# admitted; block_reason checks its inner query, functions and locking clauses.

#: Session-ending functions, refused wherever they appear. `pg_cancel_backend`
#: is included even though the main allowlist blocks it today: cancel is
#: strictly gentler than terminate, so a policy that refuses one and permits
#: the other is backwards, and in advisory mode both belong to the Executor.
_SESSION_CONTROL_RE = re.compile(r"\bpg_(terminate|cancel)_backend\s*\(", re.IGNORECASE)


#: What the vendored ``execute_read_only_db_query`` says when it refuses EXPLAIN ANALYZE, without
#: the statement it quotes. The allowlist says it first, so the call counts among the refusals.
_PLAN_ONLY_REASON = (
    "EXPLAIN ANALYZE is not allowed: ANALYZE executes the statement. "
    "Only plan-only EXPLAIN is permitted."
)


def _explain_analyze_reason(statements: Any) -> str | None:
    """The plan-only refusal when a statement is EXPLAIN with an ANALYZE option, whatever its
    value: the vendored tool refuses ``ANALYZE false`` too. PostgreSQL spells ANALYSE the same."""
    for statement in statements:
        node = statement.stmt
        if isinstance(node, ast.ExplainStmt) and any(
            option.defname == "analyze" for option in node.options or ()
        ):
            return _PLAN_ONLY_REASON
    return None


def read_only_block_reason(sql: str, *, plan_only: bool = False) -> str | None:
    """Why an advisory agent may not run ``sql``, or ``None`` if it may.

    Applied *in addition to* :func:`block_reason`, never instead of it. This
    narrows what is permitted; it can only ever refuse more.

    Args:
        sql: The statement.
        plan_only: Also refuse EXPLAIN with ANALYZE, which runs its statement. The AgentEats
            agent's read tool refuses it, so its paths ask for it here and the call is counted
            as a refusal. The default leaves EXPLAIN (ANALYZE) of a read allowed, which
            ``explain_query_plan`` relies on.
    """
    control = _control_character_reason(sql)
    if control:
        return control
    try:
        session_control = _calls_function(sql, "pg_terminate_backend") or _calls_function(
            sql, "pg_cancel_backend"
        )
    except Exception as exc:
        return _PARSER_FAILURE.format(exc=exc)
    if session_control or _SESSION_CONTROL_RE.search(sql):
        return (
            "ending or cancelling a session is an Executor action, not an advisory one: "
            "propose it and let an approved, re-verified execution path run it"
        )
    statements = _pg_ast(sql)
    writes = _WriteNodeVisitor()
    failure = _walk_or_refuse(writes, statements)
    if failure:
        return failure
    if writes.found or any(
        not isinstance(statement.stmt, (ast.SelectStmt, ast.ExplainStmt, ast.VariableShowStmt))
        for statement in statements
    ):
        return (
            "This statement changes database state, and this agent is advisory: "
            "read-only investigation only, with any change proposed rather than run"
        )
    return _explain_analyze_reason(statements) if plan_only else None
