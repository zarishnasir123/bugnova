import axios, { type InternalAxiosRequestConfig } from "axios";

import type { components } from "@/api/schema";

type TokenPair = components["schemas"]["TokenPair"];
type ErrorBody = components["schemas"]["Error"];

interface AuthenticatedRequest extends InternalAxiosRequestConfig {
  sessionEpoch?: number;
  sentAccessToken?: string;
  retried?: boolean;
}

const baseURL = (import.meta.env.VITE_API_BASE_URL?.trim() || import.meta.env.BASE_URL + "api").replace(/\/+$/, "");
export const apiDocumentationUrl = baseURL + "/docs/";

export const publicApi = axios.create({ baseURL, timeout: 15000, withCredentials: false });
export const api = axios.create({ baseURL, timeout: 15000, withCredentials: false });

let tokens: TokenPair | null = null;
let sessionEpoch = 0;
let refreshWork: { epoch: number; promise: Promise<string> } | undefined;
const invalidationListeners = new Set<() => void>();

export function installTokens(pair: TokenPair) {
  sessionEpoch += 1;
  tokens = pair;
  refreshWork = undefined;
}

export function currentRefreshToken() {
  return tokens?.refresh_token;
}

export function clearTokens() {
  sessionEpoch += 1;
  tokens = null;
  refreshWork = undefined;
  for (const listener of invalidationListeners) listener();
}

export function onSessionInvalidated(listener: () => void) {
  invalidationListeners.add(listener);
  return () => {
    invalidationListeners.delete(listener);
  };
}

function rotateToken(epoch: number) {
  if (refreshWork?.epoch === epoch) return refreshWork.promise;

  const refreshToken = tokens?.refresh_token;
  if (!refreshToken || epoch !== sessionEpoch) {
    return Promise.reject(new Error("Your session has ended. Sign in again."));
  }

  const promise = publicApi
    .post<TokenPair>("/auth/refresh/", { refresh_token: refreshToken })
    .then(({ data }) => {
      if (epoch !== sessionEpoch) throw new Error("Your session has ended. Sign in again.");
      tokens = data;
      return data.access_token;
    })
    .catch((error: unknown) => {
      if (epoch === sessionEpoch) clearTokens();
      throw error;
    })
    .finally(() => {
      if (refreshWork?.promise === promise) refreshWork = undefined;
    });

  refreshWork = { epoch, promise };
  return promise;
}

api.interceptors.request.use((config: AuthenticatedRequest) => {
  config.sessionEpoch ??= sessionEpoch;
  if (config.sessionEpoch !== sessionEpoch) throw new axios.CanceledError("Session changed");
  config.sentAccessToken = tokens?.access_token;
  if (config.sentAccessToken) config.headers.set("Authorization", "Bearer " + config.sentAccessToken);
  return config;
});

api.interceptors.response.use(undefined, async (error: unknown) => {
  if (!axios.isAxiosError(error) || error.response?.status !== 401 || !error.config) throw error;
  const config = error.config as AuthenticatedRequest;
  if (!config.sentAccessToken || !tokens || config.sessionEpoch !== sessionEpoch) throw error;

  if (config.retried) {
    if (config.sentAccessToken === tokens.access_token) clearTokens();
    throw error;
  }

  config.retried = true;
  // A late 401 may belong to the previous access token after a successful rotation.
  if (config.sentAccessToken === tokens.access_token) await rotateToken(sessionEpoch);
  if (config.signal?.aborted || config.sessionEpoch !== sessionEpoch) {
    throw new axios.CanceledError("Request no longer belongs to the active session");
  }
  return api.request(config);
});

export function apiError(error: unknown) {
  const response = axios.isAxiosError<ErrorBody>(error) ? error.response : undefined;
  const status = response?.status;
  const problem = response?.data?.error;
  const retryHeader = response?.headers?.["retry-after"];
  const seconds = typeof retryHeader === "string" ? Number(retryHeader) : NaN;
  const retryAfter = Number.isFinite(seconds) && seconds >= 0 ? seconds : undefined;

  let message = problem?.message || "Unable to reach BugNova. Check your connection and try again.";
  if (status === 429) {
    message = retryAfter === undefined
      ? "Too many requests. Try again shortly."
      : "Too many requests. Try again in " + retryAfter + " seconds.";
  } else if (status && status >= 500) {
    message = "BugNova could not complete this request. Try again shortly.";
  } else if (status === 401 && !problem?.message) {
    message = "Your session has ended. Sign in again.";
  }
  return {
    message,
    status,
    code: problem?.code,
    fields: problem?.details?.fields,
    blockers: problem?.details?.blockers,
    requestId: response?.data?.request_id,
    retryAfter,
  };
}
