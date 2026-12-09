import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { format } from "date-fns";
import { ArrowLeft, ArrowRight, Box, CircleAlert, GitMerge, ListPlus, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { api, apiError } from "@/api/client";
import type { components } from "@/api/schema";
import { EmptyState, Notice, PageHeader, Spinner, StatusBadge } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { ActivityList, useActivity } from "@/features/activity/pages";
import "@/features/account/workspace.css";
import { useProject } from "@/layouts/project-context";

type Analytics = components["schemas"]["ProjectReleaseStatistics"];
type ReleasePage = components["schemas"]["ReleasePage"];
type Detail = components["schemas"]["ReleaseDetail"];
type Readiness = components["schemas"]["ReleaseReadiness"];
type BugPage = components["schemas"]["BugPage"];

const releaseSchema = z.object({
  version: z.string().trim().max(50, "Use 50 characters or fewer.")
    .regex(/^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$/, "Use a version such as 1.2.0."),
  description: z.string().trim().max(10000, "Use 10,000 characters or fewer."),
});
type CreateInput = z.infer<typeof releaseSchema>;

function path(projectId: number, releaseId?: number) {
  return "/projects/" + projectId + "/releases" + (releaseId === undefined ? "" : "/" + releaseId);
}

function Progress({ value, label }: { value: number; label: string }) {
  return (
    <div className="workspace-progress">
      <progress aria-label={label} max={100} value={value} />
      <span className="mono">{value}%</span>
    </div>
  );
}

function NewRelease({ projectId }: { projectId: number }) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const form = useForm<CreateInput>({ resolver: zodResolver(releaseSchema), defaultValues: { version: "", description: "" } });
  const create = useMutation({
    mutationFn: async (value: CreateInput) =>
      (await api.post<components["schemas"]["ReleaseCreated"]>(path(projectId) + "/", value)).data,
    onSuccess: async (release) => {
      toast.success("Release created");
      await queryClient.invalidateQueries({ queryKey: ["project", projectId] });
      navigate(path(projectId, release.id));
    },
    onError: (error) => {
      const problem = apiError(error);
      for (const field of ["version", "description"] as const) {
        const message = problem.fields?.[field]?.[0];
        if (message) form.setError(field, { message });
      }
    },
  });
  function changeOpen(visible: boolean) {
    setOpen(visible);
    if (!visible) {
      form.reset();
      create.reset();
    }
  }
  return (
    <Dialog open={open} onOpenChange={(visible) => { if (!create.isPending) changeOpen(visible); }}>
      <DialogTrigger asChild><Button><Plus size={16} /> Create release</Button></DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Create release</DialogTitle>
          <DialogDescription>Plan a version before assigning issues to its scope.</DialogDescription>
        </DialogHeader>
        <form className="form-grid" onSubmit={form.handleSubmit((value) => create.mutate(value))}>
          {create.error && <Notice tone="error">{apiError(create.error).message}</Notice>}
          <label className="field">Version
            <input className="input mono" placeholder="1.2.0" {...form.register("version")} />
            {form.formState.errors.version && <span role="alert">{form.formState.errors.version.message}</span>}
          </label>
          <label className="field">Description <span className="muted">(optional)</span>
            <textarea className="textarea" rows={4} {...form.register("description")} />
            {form.formState.errors.description && <span role="alert">{form.formState.errors.description.message}</span>}
          </label>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={create.isPending} onClick={() => changeOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={create.isPending}>{create.isPending ? "Creating…" : "Create release"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function ReleasesPage() {
  const project = useProject();
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const releaseList = useQuery({
    queryKey: ["project", project.id, "releases", status, page],
    queryFn: async ({ signal }) => (await api.get<ReleasePage>(path(project.id) + "/", {
      signal, params: { page, ...(status ? { status } : {}) },
    })).data,
  });
  const analytics = useQuery({
    queryKey: ["project", project.id, "release-analytics"],
    queryFn: async ({ signal }) =>
      (await api.get<Analytics>("/projects/" + project.id + "/analytics/releases/", { signal })).data,
  });

  return (
    <div className="stack">
      <PageHeader title="Releases" description="Track software versions and their verification progress.">
        {project.role === "LEAD" && <NewRelease projectId={project.id} />}
      </PageHeader>
      <section className="panel">
        <div className="panel-header workspace-list-header">
          <div className="workspace-section-title"><Box size={17} /><strong>Project releases</strong></div>
          <select className="select" aria-label="Filter releases by status" value={status}
            onChange={(event) => { setStatus(event.target.value); setPage(1); }}>
            <option value="">All statuses</option><option value="PLANNED">Planned</option><option value="RELEASED">Released</option>
          </select>
        </div>
        {releaseList.isPending && <Spinner />}
        {releaseList.isError && <Notice tone="error">{apiError(releaseList.error).message}</Notice>}
        {analytics.isError && <Notice tone="error">Verification progress could not be loaded.</Notice>}
        {releaseList.isSuccess && (releaseList.data.results.length ? <>
          <div className="workspace-table-scroll">
            <table className="data-table">
              <thead><tr><th scope="col">Version</th><th scope="col">Status</th><th scope="col">Readiness</th><th scope="col">Verified</th><th scope="col">Progress</th></tr></thead>
              <tbody>{releaseList.data.results.map((release) => {
                const stats = analytics.data?.results.find((item) => item.release_id === release.id);
                return (
                  <tr key={release.id}>
                    <td><Link className="workspace-item-link mono" to={path(project.id, release.id)}>v{release.version} <ArrowRight size={13} /></Link></td>
                    <td><StatusBadge status={release.status} /></td>
                    <td>{stats ? <StatusBadge status={stats.readiness} /> : <span className="muted">—</span>}</td>
                    <td className="mono">{stats ? stats.verified_bugs + " / " + stats.total_bugs : "—"}</td>
                    <td>{stats ? <Progress label={"Version " + release.version + " verification"} value={stats.progress_percentage} /> : <span className="muted">—</span>}</td>
                  </tr>
                );
              })}</tbody>
            </table>
          </div>
          <div className="workspace-pagination">
            <span className="muted mono">Page {page} of {releaseList.data.total_pages}</span>
            <div className="actions">
              <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
              <Button variant="outline" size="sm" disabled={page >= releaseList.data.total_pages} onClick={() => setPage(page + 1)}>Next</Button>
            </div>
          </div>
        </> : <EmptyState title={status ? "No releases match this status" : "No releases yet"}
          description={status ? "Change the status filter to view other releases." : "Planned versions and their verification progress will appear here."} />)}
      </section>
    </div>
  );
}

type ScopeAction = { kind: "add" } | { kind: "move" | "remove"; bugId: number };
const validId = (value: string) => /^[1-9][0-9]*$/.test(value.trim()) && Number.isSafeInteger(Number(value));

function ScopeDialog({ projectId, releaseId, action, onClose, onSaved }: { projectId: number; releaseId: number; action: ScopeAction; onClose: () => void; onSaved: () => void }) {
  const queryClient = useQueryClient();
  const [bugId, setBugId] = useState(action.kind === "add" ? "" : String(action.bugId));
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const canSubmit = validId(bugId) && Boolean(reason.trim()) && (action.kind !== "move" || validId(target));
  const mutation = useMutation({
    mutationFn: () => api.patch("/projects/" + projectId + "/bugs/" + Number(bugId) + "/target-release/", {
      target_release_id: action.kind === "add" ? releaseId : action.kind === "move" ? Number(target) : null,
      reason: reason.trim(),
    } satisfies components["schemas"]["ReleaseScopeRequest"]),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["project", projectId] });
      toast.success("Release scope updated");
      onSaved();
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (canSubmit) mutation.mutate();
  }
  const title = action.kind === "add" ? "Add issue to release" : action.kind === "move" ? "Move issue to another release" : "Remove issue from release";
  return (
    <Dialog open onOpenChange={(visible) => { if (!visible && !mutation.isPending) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{action.kind === "remove" ? "The issue will return to the project backlog." : "Only planned releases in this project can accept changes."}</DialogDescription>
        </DialogHeader>
        <form className="form-grid" onSubmit={submit}>
          {mutation.error && <Notice tone="error">{apiError(mutation.error).message}</Notice>}
          {action.kind === "add" && <label className="field">Issue ID <input className="input mono" value={bugId} onChange={(event) => setBugId(event.target.value)} inputMode="numeric" /></label>}
          {action.kind === "move" && <label className="field">Destination release ID <input className="input mono" value={target} onChange={(event) => setTarget(event.target.value)} inputMode="numeric" /></label>}
          <label className="field">Reason <textarea className="textarea" rows={3} maxLength={10000} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={mutation.isPending} onClick={onClose}>Cancel</Button>
            <Button type="submit" variant={action.kind === "remove" ? "destructive" : "default"} disabled={!canSubmit || mutation.isPending}>
              {mutation.isPending ? "Saving…" : action.kind === "add" ? "Add issue" : action.kind === "move" ? "Move issue" : "Remove issue"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function Blockers({ rows, projectId, projectKey }: { rows: Readiness["blockers"]; projectId: number; projectKey: string }) {
  return (
    <ul className="workspace-blockers">
      {rows.map((blocker) => (
        <li key={String(blocker.bug_id) + blocker.code}>
          <CircleAlert size={15} aria-hidden="true" />
          <div>
            {blocker.bug_id !== null
              ? <Link className="mono workspace-item-link" to={"/projects/" + projectId + "/issues/" + blocker.bug_id}>{projectKey}-{blocker.bug_id}</Link>
              : <strong>Release scope</strong>}
            <p className="muted">{blocker.message}</p>
          </div>
        </li>
      ))}
    </ul>
  );
}

function ApproveDialog({ detail, readiness, projectKey }: { detail: Detail; readiness: Readiness; projectKey: string }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const approve = useMutation({
    mutationFn: () => api.post(path(detail.project_id, detail.id) + "/release/"),
    onSuccess: async () => {
      toast.success("Release approved");
      await queryClient.invalidateQueries({ queryKey: ["project", detail.project_id] });
      setOpen(false);
    },
    onError: async (error) => {
      toast.error(apiError(error).message);
      await queryClient.invalidateQueries({ queryKey: ["project", detail.project_id] });
    },
  });
  const problem = approve.error ? apiError(approve.error) : undefined;

  return (
    <Dialog open={open} onOpenChange={(visible) => { if (!approve.isPending) { setOpen(visible); if (!visible) approve.reset(); } }}>
      <DialogTrigger asChild><Button disabled={!readiness.can_release}><GitMerge size={16} /> Approve release</Button></DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Approve v{detail.version}?</DialogTitle>
          <DialogDescription>BugNova will check current verification before approving and freezing the release scope.</DialogDescription>
        </DialogHeader>
        {problem && <Notice tone="error">{problem.message}</Notice>}
        {problem?.blockers?.length ? <Blockers rows={problem.blockers} projectId={detail.project_id} projectKey={projectKey} /> : null}
        <DialogFooter>
          <Button variant="outline" disabled={approve.isPending} onClick={() => { setOpen(false); approve.reset(); }}>Cancel</Button>
          <Button disabled={approve.isPending || !readiness.can_release} onClick={() => approve.mutate()}>
            {approve.isPending ? "Approving…" : "Approve release"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function ReleaseDetailPage() {
  const project = useProject();
  const releaseId = Number(useParams().releaseId);
  const valid = Number.isSafeInteger(releaseId) && releaseId > 0;
  const [scope, setScope] = useState<ScopeAction | null>(null);
  const [issuePage, setIssuePage] = useState(1);
  const [eventPage, setEventPage] = useState(1);
  const key = ["project", project.id, "releases", releaseId];
  const url = path(project.id, releaseId) + "/";
  const release = useQuery({
    queryKey: key,
    queryFn: async ({ signal }) => (await api.get<Detail>(url, { signal })).data,
    enabled: valid,
  });
  const readiness = useQuery({
    queryKey: [...key, "readiness"],
    queryFn: async ({ signal }) => (await api.get<Readiness>(url + "readiness/", { signal })).data,
    refetchOnMount: "always",
    enabled: release.isSuccess,
  });
  const issues = useQuery({
    queryKey: [...key, "issues", issuePage],
    queryFn: async ({ signal }) => (await api.get<BugPage>("/projects/" + project.id + "/bugs/", {
      signal, params: { target_release_id: releaseId, page: issuePage },
    })).data,
    enabled: release.isSuccess,
  });
  const activity = useActivity(project.id, eventPage, release.isSuccess);

  if (!valid) return <EmptyState title="Release not found" />;
  if (release.isPending) return <Spinner />;
  if (release.isError) return <Notice tone="error">{apiError(release.error).message}</Notice>;
  const detail = release.data;
  const manageable = project.role === "LEAD" && detail.status === "PLANNED";
  const events = activity.data?.results.filter((event) => event.release_id === releaseId) ?? [];

  return (
    <div className="stack">
      <Link className="workspace-back" to={path(project.id)}><ArrowLeft size={15} /> Releases</Link>
      <PageHeader title={<span className="mono">v{detail.version}</span>} description={detail.description || undefined}>
        <StatusBadge status={detail.status} />
        {manageable && readiness.data && <ApproveDialog detail={detail} readiness={readiness.data} projectKey={project.key} />}
      </PageHeader>
      <div className="workspace-release-layout">
        <section className="panel workspace-padded">
          <div className="workspace-list-header"><h2>Release readiness</h2>{readiness.data && <StatusBadge status={readiness.data.readiness} />}</div>
          {readiness.isPending && <Spinner />}
          {readiness.isError && <Notice tone="error">{apiError(readiness.error).message}</Notice>}
          {readiness.data && <>
            <dl className="workspace-metrics">
              <div><dt>Selected bugs</dt><dd>{readiness.data.total_bugs}</dd></div>
              <div><dt>Verified</dt><dd>{readiness.data.verified_bugs}</dd></div>
              <div><dt>Pending</dt><dd>{readiness.data.pending_bugs}</dd></div>
            </dl>
            <Progress label="Release verification progress" value={readiness.data.progress_percentage} />
            {readiness.data.blockers.length > 0 && <Blockers rows={readiness.data.blockers} projectId={project.id} projectKey={project.key} />}
          </>}
        </section>
        <section className="panel workspace-padded">
          <h2>Release information</h2>
          <dl className="workspace-details workspace-release-meta">
            <div><dt>Release ID</dt><dd className="mono">#{detail.id}</dd></div>
            <div><dt>Created</dt><dd><time dateTime={detail.created_at}>{format(new Date(detail.created_at), "PP")}</time></dd></div>
            <div><dt>Created by</dt><dd>User #{detail.created_by_id}</dd></div>
            {detail.released_at && <div><dt>Approved</dt><dd><time dateTime={detail.released_at}>{format(new Date(detail.released_at), "PPp")}</time></dd></div>}
            {detail.released_by_id && <div><dt>Approved by</dt><dd>User #{detail.released_by_id}</dd></div>}
          </dl>
          {detail.status === "RELEASED" && <p className="muted">Scope is locked for this released version.</p>}
        </section>
      </div>
      <section className="panel">
        <div className="panel-header workspace-list-header"><strong>Release scope</strong>
          {manageable && <Button variant="outline" size="sm" onClick={() => setScope({ kind: "add" })}><ListPlus size={16} /> Add issue</Button>}
        </div>
        {issues.isPending && <Spinner />}
        {issues.isError && <Notice tone="error">{apiError(issues.error).message}</Notice>}
        {issues.isSuccess && (issues.data.results.length ? <>
          <div className="workspace-table-scroll">
            <table className="data-table">
              <thead><tr><th scope="col">Issue</th><th scope="col">Status</th><th scope="col">Severity</th>{manageable && <th scope="col">Scope actions</th>}</tr></thead>
              <tbody>{issues.data.results.map((issue) => (
                <tr key={issue.id}>
                  <td><Link className="workspace-item-link" to={"/projects/" + project.id + "/issues/" + issue.id}><span className="mono muted">{project.key}-{issue.id}</span> {issue.title}</Link></td>
                  <td><StatusBadge status={issue.status} /></td>
                  <td>{issue.severity ? <StatusBadge status={issue.severity} /> : "—"}</td>
                  {manageable && <td><div className="actions">
                    <Button size="sm" variant="ghost" onClick={() => setScope({ kind: "move", bugId: issue.id })}>Move</Button>
                    <Button size="sm" variant="ghost" onClick={() => setScope({ kind: "remove", bugId: issue.id })}>Remove</Button>
                  </div></td>}
                </tr>
              ))}</tbody>
            </table>
          </div>
          <div className="workspace-pagination">
            <span className="muted mono">Page {issuePage} of {issues.data.total_pages}</span>
            <div className="actions">
              <Button size="sm" variant="outline" disabled={issuePage <= 1} onClick={() => setIssuePage(issuePage - 1)}>Previous</Button>
              <Button size="sm" variant="outline" disabled={issuePage >= issues.data.total_pages} onClick={() => setIssuePage(issuePage + 1)}>Next</Button>
            </div>
          </div>
        </> : <EmptyState title="No issues in scope" description="A planned release needs at least one selected issue to become ready." />)}
      </section>
      <section className="panel">
        <div className="panel-header workspace-list-header"><strong>Release activity</strong></div>
        {activity.isPending && <Spinner />}
        {activity.isError && <Notice tone="error">{apiError(activity.error).message}</Notice>}
        {activity.isSuccess && <>
          {events.length ? <ActivityList events={events} projectId={project.id} projectKey={project.key} /> : <EmptyState title="No release events on this page" />}
          <div className="workspace-pagination">
            <span className="muted">Project activity page {eventPage} of {activity.data.total_pages}</span>
            <div className="actions">
              <Button variant="outline" size="sm" disabled={eventPage <= 1} onClick={() => setEventPage(eventPage - 1)}>Previous</Button>
              <Button variant="outline" size="sm" disabled={eventPage >= activity.data.total_pages} onClick={() => setEventPage(eventPage + 1)}>Next</Button>
            </div>
          </div>
        </>}
      </section>
      {scope && manageable && <ScopeDialog projectId={project.id} releaseId={releaseId} action={scope} onClose={() => setScope(null)} onSaved={() => { setIssuePage(1); setEventPage(1); setScope(null); }} />}
    </div>
  );
}
