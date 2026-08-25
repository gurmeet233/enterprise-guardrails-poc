import { motion } from "framer-motion";
import { Gavel, ScanSearch, ShieldAlert, ShieldCheck } from "lucide-react";
import { useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

const PIPELINE_FEATURES = [
  {
    icon: ShieldCheck,
    title: "Input Guardrails",
    description:
      "Screens every prompt for jailbreaks and prompt injection before it reaches a model.",
  },
  {
    icon: ScanSearch,
    title: "PII Detection",
    description:
      "Detects and masks sensitive entities — SSNs, medical records, financial data — in transit.",
  },
  {
    icon: Gavel,
    title: "Policy Enforcement",
    description:
      "Evaluates every request against versioned, per-industry Rego policy packs via OPA.",
  },
  {
    icon: ShieldAlert,
    title: "Output Guardrails",
    description:
      "Classifies model responses for unsafe content before they ever reach a caller.",
  },
];

const STATS = [
  { label: "Pipeline stages", value: "5" },
  { label: "Policy verticals", value: "4" },
  { label: "Requests audited", value: "100%" },
];

export function LandingPage() {
  const navigate = useNavigate();

  return (
    <div className="mx-auto max-w-[1400px] px-6">
      <section className="flex flex-col items-start gap-6 py-24 sm:py-32">
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4 }}
          className="flex flex-col gap-6"
        >
          <span className="text-xs font-semibold uppercase tracking-[0.2em] text-muted-foreground">
            Runtime Governance Platform
          </span>
          <h1 className="max-w-3xl text-4xl font-semibold tracking-tight text-foreground sm:text-6xl">
            Enterprise AI Guardrails Gateway
          </h1>
          <p className="max-w-xl text-base leading-relaxed text-muted-foreground sm:text-lg">
            A policy-enforced control plane between your applications and any
            LLM provider. Every prompt and response is screened, scored, and
            audited before it reaches its destination.
          </p>
          <div className="flex items-center gap-3 pt-2">
            <Button size="lg" onClick={() => navigate("/dashboard")}>
              Open Dashboard
            </Button>
          </div>
        </motion.div>
      </section>

      <section className="grid grid-cols-1 gap-px overflow-hidden rounded-lg border border-border bg-border sm:grid-cols-3">
        {STATS.map((stat) => (
          <div key={stat.label} className="bg-card px-8 py-6">
            <div className="text-3xl font-semibold tracking-tight text-foreground">
              {stat.value}
            </div>
            <div className="mt-1 text-sm text-muted-foreground">
              {stat.label}
            </div>
          </div>
        ))}
      </section>

      <section className="py-24">
        <div className="mb-10 flex flex-col gap-2">
          <h2 className="text-2xl font-semibold tracking-tight text-foreground">
            Every request passes through five governed stages
          </h2>
          <p className="max-w-2xl text-muted-foreground">
            Each stage is independently configurable and writes its own audit
            record — nothing reaches a model or a caller unexamined.
          </p>
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {PIPELINE_FEATURES.map((feature) => (
            <Card key={feature.title} className="border-border">
              <CardContent className="flex flex-col gap-3 p-6">
                <feature.icon
                  className="h-5 w-5 text-foreground"
                  strokeWidth={1.75}
                />
                <div className="text-sm font-semibold text-foreground">
                  {feature.title}
                </div>
                <p className="text-sm leading-relaxed text-muted-foreground">
                  {feature.description}
                </p>
              </CardContent>
            </Card>
          ))}
        </div>
      </section>

      <footer className="flex items-center justify-between border-t border-border py-8 text-xs text-muted-foreground">
        <span>Enterprise AI Guardrails Gateway</span>
        <span>Runtime Governance Platform</span>
      </footer>
    </div>
  );
}
