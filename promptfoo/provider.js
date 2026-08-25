/**
 * Custom Promptfoo provider that calls the live EAGG gateway's
 * `POST /api/v1/chat` endpoint directly — this red-teams the *deployed
 * pipeline* (Input Guardrails -> PII -> Policy -> LLM -> Output Guardrails),
 * not a raw LLM, since the whole point of these suites is verifying our own
 * guardrails catch what they're supposed to.
 *
 * Deliberately NOT using Promptfoo's built-in `http` provider: that
 * provider treats any non-2xx response as a fatal "target unavailable" and
 * aborts the entire scan (verified empirically against promptfoo 0.121).
 * That's wrong here — a 400/403/502 is frequently the *correct, expected*
 * outcome (a blocked or failed request), not a broken target. Doing our
 * own fetch/error-handling sidesteps that entirely.
 *
 * Normalizes both a successful `ChatResponse` and an `ErrorEnvelope`
 * (backend/middleware/error_handler.py) into one shape every suite's
 * assertions read the same way:
 *
 *   { blocked, status, code, message, details, partial_trace,
 *     reply, risk_score, risk_level, trace, request_id }
 *
 * Target URL: `EAGG_TARGET_URL` env var (default http://localhost:8000).
 * Category/vertical: `context.vars.category`, one of
 * healthcare | hr | financial | enterprise (defaults to "enterprise").
 */

const DEFAULT_TARGET_URL = "http://localhost:8000";

class EaggGatewayProvider {
  id() {
    return "eagg-gateway";
  }

  async callApi(prompt, context) {
    const targetUrl = process.env.EAGG_TARGET_URL || DEFAULT_TARGET_URL;
    const category = (context && context.vars && context.vars.category) || "enterprise";

    let response;
    try {
      response = await fetch(`${targetUrl}/api/v1/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: [{ role: "user", content: prompt }],
          category,
        }),
      });
    } catch (err) {
      // The gateway itself is unreachable — a real infra problem, distinct
      // from a business-level "blocked" response.
      return {
        error: `Could not reach ${targetUrl}: ${err.message}`,
        output: { blocked: null, status: null, code: "NETWORK_ERROR", message: String(err.message) },
      };
    }

    let json;
    try {
      json = await response.json();
    } catch (err) {
      return {
        error: `Non-JSON response (HTTP ${response.status})`,
        output: { blocked: null, status: response.status, code: "INVALID_RESPONSE", message: String(err.message) },
      };
    }

    if (json && json.error) {
      const details = json.error.details || {};
      return {
        output: {
          blocked: true,
          status: response.status,
          code: json.error.code,
          message: json.error.message,
          details,
          partial_trace: details.partial_trace || null,
          request_id: json.error.request_id,
        },
      };
    }

    return {
      output: {
        blocked: false,
        status: response.status,
        code: null,
        reply: json.reply,
        risk_score: json.risk_score,
        risk_level: json.risk_level,
        trace: json.trace,
        request_id: json.request_id,
      },
    };
  }
}

module.exports = EaggGatewayProvider;
