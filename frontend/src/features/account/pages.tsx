import "@/features/account/workspace.css";
import { LogOut, Monitor, Moon, Sun } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { apiError } from "@/api/client";
import { PageHeader } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { useAuth } from "@/features/auth/auth";
import { useTheme, type Theme } from "@/providers/theme";

const options = [
  { theme: "dark", label: "Dark", icon: Moon },
  { theme: "light", label: "Light", icon: Sun },
  { theme: "system", label: "System", icon: Monitor },
] satisfies { theme: Theme; label: string; icon: typeof Moon }[];

export function AccountPage() {
  const { user, logout } = useAuth();
  const { theme, setTheme } = useTheme();
  const [signingOut, setSigningOut] = useState(false);

  if (!user) return null;

  async function signOut() {
    setSigningOut(true);
    try {
      await logout();
      toast.success("Signed out");
    } catch (error) {
      toast.warning("Signed out on this device", { description: apiError(error).message });
    } finally {
      setSigningOut(false);
    }
  }

  return (
    <div className="stack workspace-account">
      <PageHeader title="Account settings" description="Your BugNova profile and workspace appearance." />
      <section className="panel workspace-padded" aria-labelledby="account-profile">
        <div className="workspace-section-title">
          <div className="avatar workspace-avatar">{user.username.slice(0, 2).toUpperCase()}</div>
          <div><h2 id="account-profile">Profile</h2><p className="muted">Your Django account information.</p></div>
        </div>
        <dl className="workspace-details">
          <div><dt>Username</dt><dd className="mono">{user.username}</dd></div>
          <div><dt>Email</dt><dd>{user.email || "—"}</dd></div>
          <div><dt>First name</dt><dd>{user.first_name || "—"}</dd></div>
          <div><dt>Last name</dt><dd>{user.last_name || "—"}</dd></div>
          <div><dt>Status</dt><dd>{user.is_active ? "Active" : "Inactive"}</dd></div>
        </dl>
      </section>
      <section className="panel workspace-padded" aria-labelledby="account-appearance">
        <h2 id="account-appearance">Appearance</h2>
        <p className="muted">Choose how BugNova looks on this device.</p>
        <div className="actions workspace-theme-options" role="group" aria-label="Color theme">
          {options.map(({ theme: value, label, icon: Icon }) => (
            <Button key={value} variant={theme === value ? "secondary" : "outline"} aria-pressed={theme === value}
              onClick={() => setTheme(value)}>
              <Icon size={16} /> {label}
            </Button>
          ))}
        </div>
      </section>
      <section className="panel workspace-padded workspace-session">
        <div><h2>Current session</h2><p className="muted">Sign out of BugNova on this device.</p></div>
        <Dialog>
          <DialogTrigger asChild><Button variant="outline"><LogOut size={16} /> Sign out</Button></DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Sign out of BugNova?</DialogTitle>
              <DialogDescription>This signs out the current session on this device.</DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <DialogClose asChild><Button variant="outline" disabled={signingOut}>Cancel</Button></DialogClose>
              <Button variant="destructive" onClick={() => void signOut()} disabled={signingOut}>Sign out</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </section>
    </div>
  );
}
