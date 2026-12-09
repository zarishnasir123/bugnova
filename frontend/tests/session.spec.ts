import { readFile } from "node:fs/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

import { expect, test } from "@playwright/test";
import axios, { type InternalAxiosRequestConfig } from "axios";
import ts from "typescript";

function ok(config: InternalAxiosRequestConfig, data: unknown) {
  return { config, data, status: 200, statusText: "OK", headers: {} };
}

function unauthorized(config: InternalAxiosRequestConfig) {
  return new axios.AxiosError("Unauthorized", "ERR_BAD_REQUEST", config, undefined, {
    config, headers: {}, data: {}, status: 401, statusText: "Unauthorized",
  });
}

const delay = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

test("concurrent and late 401s share a rotation and a signed-out refresh cannot restore credentials", async () => {
  // Run the application's actual Axios interceptors with fake transport responses.
  // No service or real credentials are needed for this isolated concurrency test.
  const sourcePath = new URL("../src/api/client.ts", import.meta.url);
  const axiosEntry = fileURLToPath(new URL("../node_modules/axios/index.js", import.meta.url));
  const source = (await readFile(sourcePath, "utf8"))
    .replace('from "axios"', "from " + JSON.stringify(pathToFileURL(axiosEntry).href))
    .replace("import.meta.env.VITE_API_BASE_URL", '"/api"');
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
  });
  const client = await import("data:text/javascript;base64," + Buffer.from(outputText).toString("base64")) as typeof import("../src/api/client");
  const { api, publicApi, clearTokens, currentRefreshToken, installTokens, onSessionInvalidated } = client;
  const oldPair = { access_token: "synthetic-old-access", refresh_token: "synthetic-original-refresh", token_type: "Bearer" } as const;
  const newPair = { access_token: "synthetic-new-access", refresh_token: "synthetic-replacement-refresh", token_type: "Bearer" } as const;

  let rotations = 0;
  let requests = 0;
  publicApi.defaults.adapter = async (config) => {
    rotations++;
    expect(JSON.parse(config.data).refresh_token).toBe(oldPair.refresh_token);
    await delay(20);
    return ok(config, newPair);
  };
  api.defaults.adapter = async (config) => {
    requests++;
    if (config.headers.get("Authorization") !== "Bearer " + newPair.access_token) {
      if (config.url === "/late/") await delay(50);
      throw unauthorized(config);
    }
    return ok(config, { ok: true });
  };
  installTokens(oldPair);
  let invalidations = 0;
  const unsubscribe = onSessionInvalidated(() => invalidations++);
  try {
    const results = await Promise.all([api.get("/first/"), api.get("/second/"), api.get("/late/")]);
    expect(results.every(({ data }) => data.ok)).toBe(true);
    expect(rotations).toBe(1);
    expect(requests).toBe(6);
    expect(currentRefreshToken()).toBe(newPair.refresh_token);

    installTokens(oldPair);
    api.defaults.adapter = async (config) => { throw unauthorized(config); };
    await expect(api.get("/always-401/")).rejects.toThrow("Unauthorized");
    expect(rotations).toBe(2);
    expect(invalidations).toBe(1);
    expect(currentRefreshToken()).toBeUndefined();

    installTokens(oldPair);
    let finishRefresh = () => {};
    let notifyRefresh = () => {};
    const refreshStarted = new Promise<void>((resolve) => { notifyRefresh = resolve; });
    publicApi.defaults.adapter = (config) => {
      return new Promise((resolve) => {
        finishRefresh = () => resolve(ok(config, newPair));
        notifyRefresh();
      });
    };
    const inFlight = api.get("/while-signing-out/").then(() => false, () => true);
    await refreshStarted;
    clearTokens();
    finishRefresh();
    expect(await inFlight).toBe(true);
    expect(currentRefreshToken()).toBeUndefined();
  } finally {
    unsubscribe();
  }
});
