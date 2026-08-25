// Mirrors backend/schemas/common.py::HealthStatus. Kept in sync manually
// for now; see shared/types for contracts intended to be generated/shared
// across both frontend and backend in a later phase.
export interface HealthStatus {
  status: string;
  app_name: string;
  app_env: string;
  api_version: string;
}
