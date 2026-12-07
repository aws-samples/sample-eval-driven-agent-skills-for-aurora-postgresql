// These attributes come from the executor's current ownership registry, never
// from a model argument or a PostgreSQL application_name string.
permit(principal == Controller::"recovery", action == Action::"checkpoint", resource)
when {
    context.binding_matches && context.fresh &&
    resource.lifecycle == "active" &&
    resource.owner == "settlement" && resource.interruption == "checkpoint"
};

permit(principal == Controller::"recovery", action == Action::"terminate", resource)
when {
    context.binding_matches && context.fresh &&
    resource.lifecycle == "active" &&
    resource.owner == "eta" && resource.interruption == "permitted"
};

permit(principal == Controller::"recovery", action == Action::"resume_consumer", resource)
when {
    context.binding_matches && context.fresh && resource.lifecycle == "active" &&
    resource.owner == "orders_cdc" && resource.interruption == "resume"
};

permit(principal == Controller::"recovery", action == Action::"resume_kitchen", resource)
when {
    context.binding_matches && context.fresh && resource.lifecycle == "active" &&
    resource.owner == "kitchen" && resource.interruption == "resume"
};

// Retiring a stream is intentionally absent from the initial executor surface.
// A lifecycle label alone cannot establish a gap-free backfill and cutover.
