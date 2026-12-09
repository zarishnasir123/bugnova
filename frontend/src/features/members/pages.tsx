import "@/features/account/workspace.css";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { zodResolver } from "@hookform/resolvers/zod";
import { format } from "date-fns";
import { Plus, UsersRound } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { api, apiError } from "@/api/client";
import type { components } from "@/api/schema";
import { EmptyState, Notice, PageHeader, Spinner } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { useProject } from "@/layouts/project-context";

type Member = components["schemas"]["ProjectMembership"];
type Role = components["schemas"]["ProjectRole"];

const roles: Record<Role, string> = { LEAD: "Lead", DEVELOPER: "Developer", QA: "QA" };
const addSchema = z.object({
  user_id: z.string().trim().regex(/^[1-9]\d*$/, "Enter the numeric user ID.")
    .refine((value) => Number.isSafeInteger(Number(value)), "Enter a valid user ID."),
  role: z.enum(["LEAD", "DEVELOPER", "QA"]),
});
type AddInput = z.infer<typeof addSchema>;

function RoleOptions() {
  return Object.entries(roles).map(([role, label]) => <option key={role} value={role}>{label}</option>);
}

function AddMemberDialog({ projectId }: { projectId: number }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const form = useForm<AddInput>({ resolver: zodResolver(addSchema), defaultValues: { user_id: "", role: "DEVELOPER" } });
  const add = useMutation({
    mutationFn: (value: AddInput) => api.post("/projects/" + projectId + "/members/", {
      user_id: Number(value.user_id), role: value.role,
    }),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["project", projectId] }),
        queryClient.invalidateQueries({ queryKey: ["projects"] }),
      ]);
      toast.success("Team membership saved");
      onOpenChange(false);
    },
    onError: (error) => {
      const problem = apiError(error);
      for (const field of ["user_id", "role"] as const) {
        const message = problem.fields?.[field]?.[0];
        if (message) form.setError(field, { message });
      }
    },
  });

  function onOpenChange(visible: boolean) {
    setOpen(visible);
    if (!visible) {
      form.reset();
      add.reset();
    }
  }

  return (
    <Dialog open={open} onOpenChange={(visible) => { if (!add.isPending) onOpenChange(visible); }}>
      <DialogTrigger asChild><Button><Plus size={16} /> Add member</Button></DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add project member</DialogTitle>
          <DialogDescription>Use the ID of an existing active BugNova account.</DialogDescription>
        </DialogHeader>
        <form className="form-grid" onSubmit={form.handleSubmit((value) => add.mutate(value))}>
          {add.error && <Notice tone="error">{apiError(add.error).message}</Notice>}
          <label className="field">User ID
            <input className="input" inputMode="numeric" {...form.register("user_id")} />
            {form.formState.errors.user_id && <span role="alert">{form.formState.errors.user_id.message}</span>}
          </label>
          <label className="field">Project role
            <select className="select" {...form.register("role")}><RoleOptions /></select>
            {form.formState.errors.role && <span role="alert">{form.formState.errors.role.message}</span>}
          </label>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={add.isPending} onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={add.isPending}>{add.isPending ? "Adding…" : "Add member"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function EditMember({ member, projectId, inactive, onClose }: { member: Member; projectId: number; inactive: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [role, setRole] = useState<Role>(member.role);
  const [active, setActive] = useState(!inactive);
  const changed = role !== member.role || active !== !inactive;
  const edit = useMutation({
    mutationFn: () => api.patch("/projects/" + projectId + "/members/" + member.id + "/", {
      ...(role !== member.role ? { role } : {}),
      ...(active !== !inactive ? { is_active: active } : {}),
    } satisfies components["schemas"]["ProjectMembershipUpdate"]),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["project", projectId] }),
        queryClient.invalidateQueries({ queryKey: ["projects"] }),
      ]);
      toast.success("Membership updated");
      onClose();
    },
  });

  return (
    <Dialog open onOpenChange={(visible) => { if (!visible && !edit.isPending) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit team membership</DialogTitle>
          <DialogDescription>Update {member.username}’s role and access in this project.</DialogDescription>
        </DialogHeader>
        <form className="form-grid" onSubmit={(event) => { event.preventDefault(); if (changed) edit.mutate(); }}>
          {edit.error && <Notice tone="error">{apiError(edit.error).message}</Notice>}
          <label className="field">Project role
            <select className="select" value={role} onChange={(event) => setRole(event.target.value as Role)}><RoleOptions /></select>
          </label>
          <label className="field">Membership
            <select className="select" value={active ? "active" : "inactive"} onChange={(event) => setActive(event.target.value === "active")}>
              <option value="active">Active</option><option value="inactive">Inactive</option>
            </select>
          </label>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={edit.isPending} onClick={onClose}>Cancel</Button>
            <Button type="submit" disabled={!changed || edit.isPending}>{edit.isPending ? "Saving…" : "Save changes"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function TeamPage() {
  const project = useProject();
  const lead = project.role === "LEAD";
  const [showInactive, setShowInactive] = useState(false);
  const [editing, setEditing] = useState<Member | null>(null);
  const inactive = lead && showInactive;
  const members = useQuery({
    queryKey: ["project", project.id, "members", !inactive],
    queryFn: async ({ signal }) => (await api.get<{ members: Member[] }>("/projects/" + project.id + "/members/", {
      params: { is_active: !inactive }, signal,
    })).data.members,
  });

  return (
    <div className="stack">
      <PageHeader title="Team members" description="Manage project access and roles.">
        {lead && <AddMemberDialog projectId={project.id} />}
      </PageHeader>
      <section className="panel">
        <div className="panel-header workspace-list-header">
          <div className="workspace-section-title"><UsersRound size={17} aria-hidden="true" /><strong>Project roster</strong></div>
          {lead && (
            <div className="actions" role="group" aria-label="Member status">
              <Button size="sm" variant={!inactive ? "secondary" : "ghost"} aria-pressed={!inactive} onClick={() => setShowInactive(false)}>Active</Button>
              <Button size="sm" variant={inactive ? "secondary" : "ghost"} aria-pressed={inactive} onClick={() => setShowInactive(true)}>Inactive</Button>
            </div>
          )}
        </div>
        {members.isPending && <Spinner />}
        {members.isError && <Notice tone="error">{apiError(members.error).message}</Notice>}
        {members.isSuccess && (members.data.length ? (
          <div className="workspace-table-scroll">
            <table className="data-table">
              <thead><tr><th scope="col">Member</th><th scope="col">Role</th><th scope="col">Status</th><th scope="col">Joined</th>{lead && <th scope="col"><span className="sr-only">Actions</span></th>}</tr></thead>
              <tbody>{members.data.map((member) => (
                <tr key={member.id}>
                  <td><div className="workspace-user-cell"><span className="avatar workspace-avatar">{member.username.slice(0, 2).toUpperCase()}</span><span><strong>{member.username}</strong><span className="mono muted workspace-user-id">ID {member.user_id}</span></span></div></td>
                  <td>{roles[member.role]}</td>
                  <td>{inactive ? "Inactive" : "Active"}</td>
                  <td><time className="muted" dateTime={member.joined_at}>{format(new Date(member.joined_at), "PP")}</time></td>
                  {lead && <td><Button size="sm" variant="ghost" onClick={() => setEditing(member)} aria-label={"Edit " + member.username}>Edit</Button></td>}
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <EmptyState title={inactive ? "No inactive memberships" : "No active members"} />)}
      </section>
      {lead && editing && <EditMember member={editing} inactive={inactive} projectId={project.id} onClose={() => setEditing(null)} />}
    </div>
  );
}
