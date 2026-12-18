// Claims select the allowed client and resource. Authentik's userinfo endpoint
// must also accept this exact access token before nginx injects any secret.
function classify(r) {
    const header = r.headersIn.Authorization || "";
    const jwt = /^Bearer [A-Za-z0-9_-]+\.([A-Za-z0-9_-]+)\.[A-Za-z0-9_-]+$/.exec(header);
    if (!jwt) return "invalid";
    try {
        const claims = JSON.parse(Buffer.from(jwt[1], "base64url").toString());
        if (typeof claims.scope !== "string" || !claims.scope.split(" ").includes("openid") ||
            !Number.isFinite(claims.exp) || claims.exp <= Date.now() / 1000)
            return "invalid";

        if (claims.iss === "https://auth.ramos.codes/application/o/ramos-pi/" &&
            claims.aud === "ramos-pi" && claims.azp === "ramos-pi" &&
            (r.variables.server_name !== "git.ramos.codes" ||
             claims.sub === "027dbcbbddf46d675405c6ac824e856b864ba0931eea10450d7788a7e6c2e49d"))
            return "oauth";

        // Open WebUI uses the original LibreChat OIDC application. Its tokens
        // are accepted only for the owner's Forgejo integration on Rigby.
        if (r.variables.server_name === "git.ramos.codes" &&
            r.variables.remote_addr === "192.168.0.23" &&
            claims.iss === "https://auth.ramos.codes/application/o/librechat/" &&
            claims.aud === "librechat" && claims.azp === "librechat" &&
            claims.sub === "f8a821cd-76ce-4f9d-aad9-3f996d46bc09")
            return "webui";
    } catch (_) {}
    return "invalid";
}
export default { classify };
