# Security Policy

## Supported Versions

Only the latest active release receives security patches and verification updates:

| Version | Supported | Notes |
| :--- | :---: | :--- |
| `V640 Custom` (`v1.6.x`) | :white_check_mark: | Active production firmware release |
| `V630 Custom` (`v1.5.x`) | :x: | Legacy release — upgrade to V640 |
| `< V630` | :x: | Unsupported |

---

## Security Architecture & Guarantees

The FiiO SR11 ZenStream firmware enforces strict embedded security principles:
1. **CSRF Protection:** All mutating REST API actions require either a verified same-origin referer or the explicit header `X-Requested-With: ZenStream`.
2. **Zero-Eval Parsing:** All CGI inputs (`src/www/cgi-bin/api.cgi`) are parsed without using `eval` or arbitrary shell execution.
3. **Fail-Closed Config Validation:** State changes must pass structural validation via `fiio-config-validator.py` before application; invalid configurations roll back automatically to `.last-good.json`.
4. **Flash NAND Protection:** Ephemeral runtime logs are pinned to `tmpfs` RAM, preventing flash partition degradation or corruption.

---

## Reporting a Vulnerability

If you discover a security vulnerability or potential exploit:
1. **Do not open a public issue.**
2. Send an email to the lead maintainer: **Le Tu Long** at `longmkt1988@gmail.com`.
3. Please include:
   - Description of the vulnerability and attack vector.
   - Proof-of-concept steps or payload.
   - Target configuration or firmware version.
4. You will receive an acknowledgment within 48 hours, followed by a remediation and security patch plan.
