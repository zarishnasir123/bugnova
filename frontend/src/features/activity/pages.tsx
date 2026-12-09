import "@/features/account/workspace.css";
import { useQuery } from "@tanstack/react-query";
import { format, formatDistanceToNow } from "date-fns";
import { Activity, ArrowDownUp, Bug, CheckCheck, ClipboardCheck, GitPullRequest, PackageCheck, RotateCcw, UserRound } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { api, apiError } from "@/api/client";
import type { components } from "@/api/schema";
import { EmptyState, Notice, PageHeader, Spinner } from "@/components/common";
import { Button } from "@/components/ui/button";
import { useProject } from "@/layouts/project-context";

type ProjectEvent = components["schemas"]["ProjectEvent"];
type ProjectEventPage = components["schemas"]["ProjectEventPage"];

const eventLabels: Record<ProjectEvent["action"], string> = {
  BUG_REPORTED: "reported a bug",
  BUG_EDITED: "edited a bug",
  BUG_TRIAGED: "triaged a bug",
  BUG_REASSIGNED: "reassigned a bug",
  WORK_STARTED: "started work",
  FIX_SUBMITTED: "submitted a fix",
  QA_PASSED: "passed QA",
  QA_FAILED: "failed QA",
  BUG_REOPENED: "reopened a bug",
  RELEASE_CREATED: "created a release",
  RELEASE_SCOPE_CHANGED: "changed release scope",
  RELEASE_APPROVED: "approved a release",
};

const eventIcons = {
  BUG_REPORTED: Bug,
  BUG_REASSIGNED: UserRound,
  WORK_STARTED: GitPullRequest,
  FIX_SUBMITTED: GitPullRequest,
  QA_PASSED: CheckCheck,
  QA_FAILED: ClipboardCheck,
  BUG_REOPENED: RotateCcw,
  RELEASE_CREATED: PackageCheck,
  RELEASE_SCOPE_CHANGED: ArrowDownUp,
  RELEASE_APPROVED: PackageCheck,
};

export function useActivity(projectId: number, page: number, enabled = true) {
  return useQuery({
    queryKey: ["project", projectId, "events", page],
    enabled,
    queryFn: async ({ signal }) =>
      (await api.get<ProjectEventPage>("/projects/" + projectId + "/events/", { params: { page }, signal })).data,
  });
}

export function ActivityList({ events, projectId, projectKey }: {
  events: ProjectEvent[];
  projectId: number;
  projectKey: string;
}) {
  return (
    <ol className="workspace-timeline">
      {events.map((event) => {
        const Icon = (event.action in eventIcons
          ? eventIcons[event.action as keyof typeof eventIcons]
          : Activity);
        const date = new Date(event.created_at);
        const bugPath = "/projects/" + projectId + "/issues/" + event.bug_id;
        const releasePath = "/projects/" + projectId + "/releases/" + event.release_id;
        return (
          <li key={event.id}>
            <span className="workspace-event-icon"><Icon size={16} aria-hidden="true" /></span>
            <div className="workspace-event-body">
              <span><strong>{event.actor_username}</strong> {eventLabels[event.action] ?? event.action.toLowerCase().replaceAll("_", " ")}</span>
              <div className="workspace-event-links">
                {event.bug_id !== null && <Link className="mono" to={bugPath}>{projectKey}-{event.bug_id}</Link>}
                {event.release_id !== null && <Link className="mono" to={releasePath}>Release #{event.release_id}</Link>}
              </div>
            </div>
            <time className="muted workspace-event-time" dateTime={event.created_at} title={format(date, "PPpp")}>
              {formatDistanceToNow(date, { addSuffix: true })}
            </time>
          </li>
        );
      })}
    </ol>
  );
}

export function ActivityPage() {
  const project = useProject();
  const [page, setPage] = useState(1);
  const activity = useActivity(project.id, page);

  return (
    <div className="stack">
      <PageHeader title="Activity history" description="Follow the actions recorded in this project’s audit log." />
      <section className="panel">
        {activity.isPending && <Spinner />}
        {activity.isError && <Notice tone="error">{apiError(activity.error).message}</Notice>}
        {activity.isSuccess && (
          activity.data.results.length ? <>
            <ActivityList events={activity.data.results} projectId={project.id} projectKey={project.key} />
            <div className="workspace-pagination">
              <span className="muted mono">Page {activity.data.page} of {activity.data.total_pages}</span>
              <div className="actions">
                <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
                <Button variant="outline" size="sm" disabled={page >= activity.data.total_pages} onClick={() => setPage(page + 1)}>Next</Button>
              </div>
            </div>
          </> : <EmptyState title="No activity yet" description="Project workflow actions will appear here as they happen." />
        )}
      </section>
    </div>
  );
}
