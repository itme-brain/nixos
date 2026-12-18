{ pkgs, lib, config, ... }:

with lib;
let
  cfg = config.modules.system.nginx;
  validateSession = {
    proxyPass = "http://127.0.0.1:9000/application/o/userinfo/?";
    extraConfig = ''
      internal;
      if ($radiance_kind = invalid) { return 401; }
      proxy_method GET;
      proxy_pass_request_body off;
      proxy_pass_request_headers off;
      proxy_set_header Content-Length "";
      proxy_set_header Host auth.ramos.codes;
      proxy_set_header X-Forwarded-Proto https;
      proxy_set_header Authorization $http_authorization;
      proxy_connect_timeout 2s;
      proxy_read_timeout 5s;
    '';
  };
  domain = "ramos.codes";
  # Each OAuth provider issues a distinct audience and subject. Keep the
  # signing credentials separate even though clients share the MCP URL.
  forgejoMcp = name: client: port: let
    secret = "forgejo-mcp-${name}";
  in {
    wantedBy = [ "multi-user.target" ];
    after = [ "nginx.service" "forgejo.service" "network-online.target" ];
    wants = [ "network-online.target" ];
    startLimitIntervalSec = 0;
    serviceConfig = {
      DynamicUser = true;
      PrivateTmp = true;
      ProtectHome = true;
      LoadCredential = "signing.pem:${config.sops.secrets.${secret}.path}";
      IPAddressDeny = "any";
      IPAddressAllow = [ "localhost" "192.168.0.154" ];
      Restart = "on-failure";
      RestartSec = 10;
      ExecStart = concatStringsSep " " [
        "${pkgs.unstable.forgejo-mcp}/bin/forgejo-mcp"
        "-transport http -host 127.0.0.1 -http-port ${toString port}"
        "-url http://127.0.0.1:9782 -forgejo-version ${config.services.forgejo.package.version}"
        "-allowed-hosts git.${domain} -auth-mode resource-server"
        "-authorization-server https://auth.${domain}/application/o/${client}/"
        "-resource https://git.${domain}/mcp -resource-audience ${client}"
        "-scopes-supported openid"
        "-forgejo-jwt-issuer https://git.${domain}/mcp-issuer/${name}"
        "-forgejo-jwt-signing-key-file %d/signing.pem"
      ];
    };
  };
  issuerLocations = name: port: listToAttrs (map (suffix: let
    path = "/mcp-issuer/${name}/${suffix}";
  in nameValuePair "= ${path}" {
    proxyPass = "http://127.0.0.1:${toString port}${path}";
    extraConfig = ''
      proxy_pass_request_headers off;
      proxy_set_header Host git.${domain};
    '';
  }) [ ".well-known/openid-configuration" "jwks.json" ]);
  privateAccessRules = concatMapStringsSep "\n" (cidr: "allow ${cidr};") cfg.privateAllowCidrs + "\ndeny all;";

in
{
  options.modules.system.nginx = {
    enable = mkEnableOption "Nginx Reverse Proxy";

    privateAllowCidrs = mkOption {
      type = types.listOf types.str;
      default = [
        "192.168.0.0/24"
        "10.8.0.0/24"
      ];
      description = ''
        CIDR ranges allowed to access private vhosts (LAN + WireGuard).
      '';
    };

  };

  # Remove after deploying an NGINX version that fixes CVE-2026-123007 and CVE-2026-123633.
  options.services.nginx.virtualHosts = mkOption {
    type = types.attrsOf (types.submodule {
      config.http2 = mkForce false;
    });
  };

  config = mkIf cfg.enable {
    networking.firewall.allowedTCPPorts = [ 80 443 ];

    systemd.services.nginx.serviceConfig.LimitNOFILE = 65536;

    environment.etc."fail2ban/filter.d/nginx-404.conf".text = ''
      [Definition]
      failregex = ^<HOST> - .+ "(GET|POST|HEAD|PUT|DELETE|PATCH) .+ HTTP/[0-9.]+" 404
      ignoreregex =
    '';

    environment.etc."fail2ban/filter.d/nginx-401.conf".text = ''
      [Definition]
      failregex = ^<HOST> - .+ "(GET|POST|HEAD|PUT|DELETE|PATCH) .+ HTTP/[0-9.]+" 401
      ignoreregex =
    '';

    services.fail2ban.jails.nginx-404 = ''
      enabled   = true
      filter    = nginx-404
      logpath   = /var/log/nginx/access.log
      maxretry  = 10
      findtime  = 10m
      bantime   = 24h
    '';

    services.fail2ban.jails.nginx-401 = ''
      enabled   = true
      filter    = nginx-401
      logpath   = /var/log/nginx/access.log
      maxretry  = 5
      findtime  = 10m
      bantime   = 24h
    '';

    security.acme = {
      acceptTerms = true;
      defaults.email = config.user.email;

      certs."${domain}" = {
        domain = "*.${domain}";
        dnsProvider = "namecheap";
        environmentFile = "/var/lib/acme/namecheap.env";
        group = "nginx";
      };
    };

    systemd.services.forgejo-mcp-pi = forgejoMcp "pi" "ramos-pi" 9783;
    systemd.services.forgejo-mcp-webui = forgejoMcp "webui" "librechat" 9784;
    services.nginx = {
      enable = true;
      additionalModules = [ pkgs.nginxModules.njs ];
      appendHttpConfig = ''
        js_import radiance from ${./radiance.js};
        js_set $radiance_kind radiance.classify;
        map $radiance_kind $forgejo_mcp_port {
          default 0;
          oauth 9783;
          webui 9784;
        }
        map $radiance_kind $radiance_upstream_auth {
          default "";
          include ${config.sops.templates."radiance-upstream.conf".path};
        }
      '';
      recommendedTlsSettings = true;
      recommendedOptimisation = true;
      recommendedGzipSettings = true;
      eventsConfig = "worker_connections 4096;";


      # Catch-all default - friendly error for unknown subdomains
      virtualHosts."_" = {
        default = true;
        useACMEHost = domain;
        forceSSL = true;
        locations."/" = {
          return = "404 'Not Found: This subdomain does not exist.'";
          extraConfig = ''
            add_header Content-Type text/plain;
          '';
        };
      };

      virtualHosts."wg.${domain}" = {
        useACMEHost = domain;
        forceSSL = true;
        locations."/" = {
          proxyPass = "http://127.0.0.1:${toString config.modules.system.wstunnel.listenPort}";
          proxyWebsockets = true;
          extraConfig = ''
            proxy_read_timeout 3600s;
            proxy_send_timeout 3600s;
          '';
        };
      };

      virtualHosts."forgejo-read-api" = {
        listen = [{ addr = "127.0.0.1"; port = 9782; }];
        locations."/".extraConfig = "return 404;";
        locations."/api/v1/" = {
          proxyPass = "http://unix:/run/forgejo/forgejo.sock:/api/v1/";
          extraConfig = ''
            limit_except GET { deny all; }
            proxy_set_header Host git.ramos.codes;
            proxy_set_header X-HTTP-Method-Override "";
          '';
        };
      };

      virtualHosts."git.${domain}".locations = issuerLocations "pi" 9783 // issuerLocations "webui" 9784 // {
        "= /_radiance_auth" = validateSession;
        "= /mcp" = {
          proxyPass = "http://127.0.0.1:$forgejo_mcp_port/mcp";
          extraConfig = ''
            auth_request /_radiance_auth;
            proxy_set_header Authorization $http_authorization;
            proxy_set_header Cookie "";
            proxy_set_header Host git.${domain};
            proxy_http_version 1.1;
            proxy_set_header Connection "";
            proxy_buffering off;
            proxy_read_timeout 3600s;
          '';
        };
      };

      virtualHosts."ai.${domain}" = {
        useACMEHost = domain;
        forceSSL = true;

        # Explicit upstream URIs avoid forwarding a differently normalized path.
        locations = let
          inference = path: {
            proxyPass = "http://192.168.0.23:9331${path}";
            extraConfig = ''
              auth_request /_radiance_auth;
              proxy_set_header Authorization $radiance_upstream_auth;
              proxy_set_header Cookie "";
              proxy_http_version 1.1;
              proxy_set_header Connection "";
              proxy_buffering off;
              proxy_read_timeout 3600s;
            '';
          };
          roots = [ "/v1" "/models" "/completion" "/completions" "/tokenize"
            "/detokenize" "/apply-template" "/ping" "/metrics" "/props" "/slots"
            "/diagnostics" "/stats" ];
        in listToAttrs (concatMap (path: [
          (nameValuePair "= ${path}" (inference path))
          (nameValuePair "^~ ${path}/" (inference "${path}/"))
        ]) roots) // {
          "= /_radiance_auth" = validateSession;
          "= /mcp/brave" = inference "/mcp/brave";
          "= /mcp/firecrawl" = inference "/mcp/firecrawl";
          # Open WebUI manages its own OIDC sessions.
          "/" = {
            proxyPass = "http://192.168.0.23:9331";
            proxyWebsockets = true;
          };
        };
      };

      virtualHosts."comfy.${domain}" = {
        useACMEHost = domain;
        forceSSL = true;
        locations."/" = {
          proxyPass = "http://192.168.0.23:8188";
          proxyWebsockets = true;
          extraConfig = privateAccessRules;
        };
      };
    };
  };
}
