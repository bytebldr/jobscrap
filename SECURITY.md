# Security Policy

## Supported Versions

Security fixes are actively applied to the current development release line:

| Version | Supported |
|---|---|
| `0.5.x` (`main`) | Yes |
| `< 0.5.0` | No (legacy architecture decommissioned) |

---

## Built-In Security Controls

JobScrap is designed around minimal dependencies and defensive defaults:

1. **SSRF Protection (`jobscrap/core/session.py`)**:
   - `is_safe_url()` restricts outbound requests to `http` and `https` schemes.
   - Resolves target hostnames and blocks private (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), loopback (`127.0.0.0/8`, `::1`), link-local / cloud metadata (`169.254.169.254`), and multicast ranges, including IPv4-mapped IPv6 and NAT64 (`64:ff9b::/96`) addresses.
2. **SQL Injection Prevention**:
   - All SQLite FTS5 catalog queries (`jobscrap/catalog/registry.py`) and job store operations (`jobscrap/storage/store.py`) use parameterized bind variables (`?` / `:key`) with no raw string interpolation.
3. **Zero Credential Footprint**:
   - Core ATS ingestion requires no API keys, cookies, or account credentials.
   - Optional proxy configuration (`JOBSCRAP_PROXY`) is read from environment variables and never persisted in catalog files.

---

## Reporting a Vulnerability

If you discover a security vulnerability (such as an SSRF bypass, SQL injection vector, or accidental credential exposure):

1. **Do not** open a public GitHub issue with exploit details.
2. Report it privately using **GitHub Security Advisories** ("Report a vulnerability" under the repository's **Security** tab).
3. Include:
   - A clear description of the vulnerability and affected file/symbol.
   - Minimal reproduction steps or a proof-of-concept.
   - Potential impact assessment.

### Response Timeline

- **Acknowledgment**: Within 48 hours of report receipt.
- **Triage & Assessment**: Within 5 business days.
- **Fix & Disclosure**: A patched release or commit will be prepared and coordinated with the reporter prior to public disclosure.
