import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowRight, Check, CircleDot, Eye, EyeOff, GitPullRequest, LoaderCircle, ShieldCheck } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useForm, type Path, type UseFormSetError } from "react-hook-form";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { apiError, publicApi } from "@/api/client";
import { Brand, SiteFooter } from "@/components/common";
import { Button } from "@/components/ui/button";

import { useAuth } from "./auth";
import "./pages.css";

const loginSchema = z.object({
  username: z.string().trim().min(1, "Enter your username."),
  password: z.string().min(1, "Enter your password."),
});

const registrationSchema = z.object({
  username: z.string().trim().min(1, "Choose a username.").max(150, "Use 150 characters or fewer.")
    .regex(/^[\p{L}\p{N}@.+_-]+$/u, "Use letters, numbers, or @ . + - _."),
  email: z.string().trim().email("Enter a valid email address.").or(z.literal("")),
  password1: z.string().min(8, "Use at least 8 characters.")
    .refine((value) => !/^\d+$/.test(value), "Use a password that is more than numbers."),
  password2: z.string().min(1, "Confirm your password."),
}).refine(({ password1, password2 }) => password1 === password2, {
  path: ["password2"],
  message: "Passwords do not match.",
});

type LoginInput = z.infer<typeof loginSchema>;
type RegistrationInput = z.infer<typeof registrationSchema>;

function applyFields<T extends LoginInput | RegistrationInput>(
  fields: Record<string, string[]> | undefined,
  known: readonly (keyof T)[],
  setError: UseFormSetError<T>,
) {
  for (const name of known) {
    const message = fields?.[String(name)]?.[0];
    if (message) setError(name as Path<T>, { message });
  }
}

function AuthFrame({ children }: { children: ReactNode }) {
  return (
    <div className="auth-screen">
      <main className="auth-layout">
        <section className="auth-main">
          <Link className="auth-mark" to="/login">
            <Brand />
          </Link>
          <div className="auth-card">{children}</div>
        </section>
        <aside className="auth-aside" aria-label="BugNova workflow">
          <div className="access-preview">
            <div className="access-preview-grid" aria-hidden="true" />
            <div className="access-preview-panel">
              <p className="access-preview-heading">Issue lifecycle</p>
              <div className="access-preview-step"><CircleDot size={16} /><span>Report</span><span>New</span></div>
              <div className="access-preview-step"><GitPullRequest size={16} /><span>Track</span><span>In progress</span></div>
              <div className="access-preview-step"><ShieldCheck size={16} /><span>Verify</span><span>Ready for QA</span></div>
              <div className="access-preview-step access-preview-last"><Check size={16} /><span>Release</span><span>Closed</span></div>
            </div>
            <div className="access-preview-copy">
              <h2>Report. Track. Verify. Release.</h2>
              <p>A workspace for teams that build and ship software.</p>
            </div>
          </div>
        </aside>
      </main>
      <SiteFooter />
    </div>
  );
}

function PasswordField({
  children,
  label,
  id,
}: {
  children(show: boolean): ReactNode;
  label: string;
  id: string;
}) {
  const [show, setShow] = useState(false);
  return (
    <div className="access-field">
      <label htmlFor={id}>{label}</label>
      <div className="access-password">
        {children(show)}
        <button
          type="button"
          className="access-password-button"
          aria-label={show ? "Hide " + label.toLowerCase() : "Show " + label.toLowerCase()}
          aria-pressed={show}
          onClick={() => setShow((visible) => !visible)}
        >
          {show ? <EyeOff size={17} /> : <Eye size={17} />}
        </button>
      </div>
    </div>
  );
}

function FieldMessage({ id, children }: { id: string; children?: ReactNode }) {
  return children ? <span className="access-field-error" id={id}>{children}</span> : null;
}

export function LoginPage() {
  const { login, user } = useAuth();
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: unknown } | null)?.from;
  const next = typeof from === "string" && (from === "/settings" || /^\/projects(?:\/|$)/.test(from))
    ? from
    : "/projects";
  const [requestError, setRequestError] = useState("");
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } =
    useForm<LoginInput>({ resolver: zodResolver(loginSchema) });

  if (user) return <Navigate to="/projects" replace />;

  const submit = handleSubmit(async ({ username, password }) => {
    setRequestError("");
    try {
      await login(username, password);
      navigate(next, { replace: true });
    } catch (error) {
      const problem = apiError(error);
      applyFields<LoginInput>(problem.fields, ["username", "password"], setError);
      setRequestError(problem.message);
    }
  });

  return (
    <AuthFrame>
      <h1>Sign in to BugNova</h1>
      <p className="muted">Enter your credentials to open your workspace.</p>
      <form className="access-form" onSubmit={submit} noValidate>
        {requestError && <div className="access-form-error" role="alert">{requestError}</div>}
        <div className="access-field">
          <label htmlFor="login-username">Username</label>
          <input className="input" id="login-username" autoComplete="username" aria-invalid={Boolean(errors.username)}
            aria-describedby={errors.username ? "login-username-error" : undefined} {...register("username")} />
          <FieldMessage id="login-username-error">{errors.username?.message}</FieldMessage>
        </div>
        <PasswordField id="login-password" label="Password">
          {(show) => (
            <input className="input" id="login-password" type={show ? "text" : "password"} autoComplete="current-password"
              aria-invalid={Boolean(errors.password)} aria-describedby={errors.password ? "login-password-error" : undefined}
              {...register("password")} />
          )}
        </PasswordField>
        <FieldMessage id="login-password-error">{errors.password?.message}</FieldMessage>
        <Button className="access-submit" type="submit" disabled={isSubmitting}>
          {isSubmitting ? <><LoaderCircle className="access-spin" size={16} /> Signing in</> : <>Sign in <ArrowRight size={16} /></>}
        </Button>
      </form>
      <p className="access-switch">New to BugNova? <Link to="/register">Create an account</Link></p>
    </AuthFrame>
  );
}

export function RegisterPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [requestError, setRequestError] = useState("");
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } =
    useForm<RegistrationInput>({ resolver: zodResolver(registrationSchema), defaultValues: { email: "" } });

  if (user) return <Navigate to="/projects" replace />;

  const submit = handleSubmit(async (values) => {
    setRequestError("");
    try {
      const { email, ...required } = values;
      await publicApi.post("/auth/register/", { ...required, ...(email ? { email } : {}) });
      toast.success("Account created", { description: "Sign in to open your workspace." });
      navigate("/login", { replace: true });
    } catch (error) {
      const problem = apiError(error);
      applyFields<RegistrationInput>(problem.fields, ["username", "email", "password1", "password2"], setError);
      setRequestError(problem.message);
    }
  });

  return (
    <AuthFrame>
      <h1>Create an account</h1>
      <p className="muted">Start your BugNova workspace.</p>
      <form className="access-form" onSubmit={submit} noValidate>
        {requestError && <div className="access-form-error" role="alert">{requestError}</div>}
        <div className="access-field">
          <label htmlFor="register-username">Username</label>
          <input className="input" id="register-username" autoComplete="username" aria-invalid={Boolean(errors.username)}
            aria-describedby={errors.username ? "register-username-error" : undefined} {...register("username")} />
          <FieldMessage id="register-username-error">{errors.username?.message}</FieldMessage>
        </div>
        <div className="access-field">
          <label htmlFor="register-email">Email <span className="muted">(optional)</span></label>
          <input className="input" id="register-email" type="email" autoComplete="email" aria-invalid={Boolean(errors.email)}
            aria-describedby={errors.email ? "register-email-error" : undefined} {...register("email")} />
          <FieldMessage id="register-email-error">{errors.email?.message}</FieldMessage>
        </div>
        <PasswordField id="register-password" label="Password">
          {(show) => (
            <input className="input" id="register-password" type={show ? "text" : "password"} autoComplete="new-password"
              aria-invalid={Boolean(errors.password1)} aria-describedby="register-password-hint register-password-error"
              {...register("password1")} />
          )}
        </PasswordField>
        <span className="muted access-password-hint" id="register-password-hint">At least 8 characters. Avoid common passwords.</span>
        <FieldMessage id="register-password-error">{errors.password1?.message}</FieldMessage>
        <PasswordField id="register-confirmation" label="Confirm password">
          {(show) => (
            <input className="input" id="register-confirmation" type={show ? "text" : "password"} autoComplete="new-password"
              aria-invalid={Boolean(errors.password2)} aria-describedby={errors.password2 ? "register-confirmation-error" : undefined}
              {...register("password2")} />
          )}
        </PasswordField>
        <FieldMessage id="register-confirmation-error">{errors.password2?.message}</FieldMessage>
        <Button className="access-submit" type="submit" disabled={isSubmitting}>
          {isSubmitting ? <><LoaderCircle className="access-spin" size={16} /> Creating account</> : <>Create account <ArrowRight size={16} /></>}
        </Button>
      </form>
      <p className="access-switch">Already have an account? <Link to="/login">Sign in</Link></p>
    </AuthFrame>
  );
}
