export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Repository = {
  id: number;
  github_account_id: number | null;
  name: string;
  full_name: string;
  account_login: string | null;
  description: string | null;
  private: boolean;
  fork: boolean;
  html_url: string | null;
  default_branch: string | null;
  language: string | null;
  stars: number;
  selected: boolean;
  analysis_status: "new" | "stale" | "analyzing" | "analyzed" | "failed" | string;
  analysis_fingerprint: string | null;
  last_analyzed_at: string | null;
  last_analysis_job_id: string | null;
  last_analysis_error: string | null;
  pushed_at: string | null;
};

export type GitHubAccount = {
  id: number;
  github_id: string;
  login: string;
  scopes: string | null;
  created_at: string;
  updated_at: string;
};

export type Evidence = {
  id: string;
  kind: string;
  title: string;
  summary: string;
  file_path: string | null;
  commit_sha: string | null;
  url: string | null;
  snippet: string | null;
  occurred_at: string | null;
  memory_terms: string[];
};

export type ProjectSummary = {
  id: string;
  repository_id: number | null;
  title: string;
  description: string;
  architecture: string;
  contribution: string;
  tech_stack: string[];
  achievements: Array<{
    title: string;
    summary: string;
    category: string;
    technologies: string[];
    evidence_ids: string[];
  }>;
  evidence_ids: string[];
  created_at: string;
};

export type Skill = {
  id: string;
  name: string;
  category: string;
  level: string;
  confidence: number;
  evidence_ids: string[];
  project_ids: string[];
};

export type TimelineEvent = {
  id: string;
  title: string;
  summary: string;
  period_start: string | null;
  period_end: string | null;
  technologies: string[];
  evidence_ids: string[];
};

export type GeneratedOutput = {
  id: string;
  type: string;
  title: string;
  content: unknown;
  evidence_ids: string[];
  created_at: string;
};

export type CareerProfile = {
  user: { id: number; name: string; email: string | null; avatar_url?: string | null };
  scorecard: { years: number; projects: number; skills: number; evidence: number; advanced_skills: number };
  projects: ProjectSummary[];
  skills: Skill[];
  timeline: TimelineEvent[];
  outputs: GeneratedOutput[];
  evidence: Evidence[];
};

export type AnalysisJob = {
  id: string;
  status: "queued" | "running" | "completed" | "failed";
  progress: number;
  message: string;
  repository_ids: number[];
  repository_status: Record<string, {
    repository_id?: number;
    full_name?: string;
    status?: string;
    fingerprint?: string;
    project_id?: string;
    evidence_count?: number;
    error?: string | null;
    updated_at?: string;
  }>;
  trace: AnalysisTrace[];
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type AnalysisTrace = {
  at: string;
  type?: "agent" | string;
  status: string;
  message: string;
  progress: number;
  repository?: string;
  agent?: string;
  label?: string;
  tier?: "light" | "heavy" | string;
  provider?: string;
  duration_ms?: number;
  input_evidence_count?: number;
  input_file_count?: number;
  cited_evidence_local_ids?: string[];
  accepted?: Record<string, number>;
  rejected?: Record<string, number>;
  summary?: string | null;
  error?: string | null;
};

export type GitHubTokenConnectResult = {
  user_id: number;
  login: string;
  repository_count: number;
  account_count: number;
};

export type AgentCatalogItem = {
  name: string;
  label: string;
  tier: "light" | "heavy" | string;
  prompt_file: string;
  prompt: string | null;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {})
    },
    ...init
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || response.statusText);
  }
  return response.json() as Promise<T>;
}

export const api = {
  repos: () => request<Repository[]>("/repos"),
  accounts: () => request<GitHubAccount[]>("/github/accounts"),
  updateRepositorySelection: (id: number, selected: boolean) =>
    request<Repository>(`/repos/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ selected })
    }),
  profile: () => request<CareerProfile>("/career/profile"),
  agents: () => request<AgentCatalogItem[]>("/analysis/agents"),
  jobs: () => request<AnalysisJob[]>("/analysis/jobs"),
  startJob: (repositoryIds: number[]) =>
    request<AnalysisJob>("/analysis/jobs", {
      method: "POST",
      body: JSON.stringify({ repository_ids: repositoryIds })
    }),
  job: (id: string) => request<AnalysisJob>(`/analysis/jobs/${id}`),
  connectGitHubToken: (token: string) =>
    request<GitHubTokenConnectResult>("/auth/github/token", {
      method: "POST",
      body: JSON.stringify({ token })
    }),
  chat: (message: string) =>
    request<{ answer: string; evidence_ids: string[] }>("/chat", {
      method: "POST",
      body: JSON.stringify({ message })
    })
};
