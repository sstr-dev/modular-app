import { appendFileSync } from "node:fs";

// Obtain short-lived credentials for a Forgejo Authorized Integration.
try {
  const { REGISTRY_AUDIENCE, ACTIONS_ID_TOKEN_REQUEST_URL,
    ACTIONS_ID_TOKEN_REQUEST_TOKEN, GITHUB_OUTPUT } = process.env;
  if (!REGISTRY_AUDIENCE || !ACTIONS_ID_TOKEN_REQUEST_URL ||
      !ACTIONS_ID_TOKEN_REQUEST_TOKEN || !GITHUB_OUTPUT) {
    throw new Error("Registry audience or workflow OIDC environment is missing");
  }
  const url = new URL(ACTIONS_ID_TOKEN_REQUEST_URL);
  url.searchParams.set("audience", REGISTRY_AUDIENCE);
  const response = await fetch(url, {
    headers: { Authorization: `Bearer ${ACTIONS_ID_TOKEN_REQUEST_TOKEN}` },
    signal: AbortSignal.timeout(30000),
    redirect: "error",
  });
  if (!response.ok) throw new Error("OIDC token request failed");
  const { value } = await response.json();
  if (typeof value !== "string" || !/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(value)) {
    throw new Error("OIDC response did not contain a valid JWT");
  }
  console.log(`::add-mask::${value}`);
  appendFileSync(GITHUB_OUTPUT, `token=${value}\n`);
} catch {
  // Do not expose response bodies, request URLs or credentials in errors.
  console.error("Unable to obtain registry credentials; check REGISTRY_AUDIENCE and OIDC configuration.");
  process.exitCode = 1;
}
