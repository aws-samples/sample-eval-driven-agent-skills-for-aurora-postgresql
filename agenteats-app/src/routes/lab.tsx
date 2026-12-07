import { createFileRoute, Outlet } from "@tanstack/react-router";
import { useMarkLabVisited } from "@/lib/workshop/lab-visit";

export const Route = createFileRoute("/lab")({
  component: LabLayout,
});

function LabLayout() {
  useMarkLabVisited();
  return <Outlet />;
}
