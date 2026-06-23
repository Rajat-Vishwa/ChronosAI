"use client";

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import ReactFlow, { Background, Controls, Edge, EdgeTypes, Node, NodeTypes } from "reactflow";
import { motion } from "framer-motion";
import {
  Activity,
  Bot,
  BrainCircuit,
  CheckCircle2,
  Clock3,
  Code2,
  ExternalLink,
  FileText,
  GitBranch,
  GitPullRequest,
  KeyRound,
  Layers3,
  Loader2,
  MessageSquareText,
  Network,
  Play,
  Search,
  Sparkles
} from "lucide-react";
import { AgentCatalogItem, AnalysisJob, api, CareerProfile, Evidence, GitHubAccount, Repository } from "@/lib/api";
import { formatPercent, shortEvidence } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Panel, PanelBody, PanelHeader } from "@/components/ui/panel";

const STABLE_NODE_TYPES: NodeTypes = {};
const STABLE_EDGE_TYPES: EdgeTypes = {};
const EMPTY_REPOS: Repository[] = [];
const EMPTY_JOBS: AnalysisJob[] = [];

export function ChronosDashboard() {
  const queryClient = useQueryClient();
  const [selectedRepoIds, setSelectedRepoIds] = useState<number[]>([]);
  const [selectionTouched, setSelectionTouched] = useState(false);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [activeEvidence, setActiveEvidence] = useState<Evidence | null>(null);
  const [chatText, setChatText] = useState("What did I actually build?");
  const [chatAnswer, setChatAnswer] = useState<string>("");
  const [githubToken, setGithubToken] = useState("");
  const [connectionMessage, setConnectionMessage] = useState("");

  const reposQuery = useQuery({ queryKey: ["repos"], queryFn: api.repos });
  const accountsQuery = useQuery({ queryKey: ["accounts"], queryFn: api.accounts });
  const profileQuery = useQuery({ queryKey: ["profile"], queryFn: api.profile });
  const agentsQuery = useQuery({ queryKey: ["agents"], queryFn: api.agents });
  const jobsQuery = useQuery({
    queryKey: ["jobs"],
    queryFn: api.jobs,
    refetchInterval: (query) =>
      query.state.data?.some((item) => item.status === "queued" || item.status === "running") ? 1600 : false
  });
  const jobs = jobsQuery.data ?? EMPTY_JOBS;
  const attachedJobId = useMemo(() => {
    const activeJob = jobs.find((item) => item.status === "queued" || item.status === "running");
    return selectedJobId ?? activeJob?.id ?? jobs[0]?.id ?? null;
  }, [jobs, selectedJobId]);
  const jobQuery = useQuery({
    queryKey: ["job", attachedJobId],
    queryFn: () => api.job(attachedJobId as string),
    enabled: Boolean(attachedJobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "completed" || status === "failed" ? false : 1200;
    }
  });

  const startJob = useMutation({
    mutationFn: api.startJob,
    onSuccess: (job) => {
      setSelectedJobId(job.id);
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    }
  });
  const updateRepoSelection = useMutation({
    mutationFn: ({ id, selected }: { id: number; selected: boolean }) => api.updateRepositorySelection(id, selected),
    onSuccess: (updated) => {
      queryClient.setQueryData<Repository[]>(["repos"], (current) =>
        current?.map((repo) => (repo.id === updated.id ? updated : repo))
      );
    }
  });
  const chat = useMutation({
    mutationFn: api.chat,
    onSuccess: (result) => setChatAnswer(result.answer)
  });
  const connectToken = useMutation({
    mutationFn: api.connectGitHubToken,
    onSuccess: (result) => {
      setGithubToken("");
      setConnectionMessage(
        `Connected ${result.login} - ${result.repository_count} repositories across ${result.account_count} account${result.account_count === 1 ? "" : "s"}`
      );
      queryClient.invalidateQueries({ queryKey: ["repos"] });
      queryClient.invalidateQueries({ queryKey: ["profile"] });
      queryClient.invalidateQueries({ queryKey: ["accounts"] });
      setSelectionTouched(false);
      setSelectedRepoIds([]);
    },
    onError: () => setConnectionMessage("Token could not be validated")
  });

  const repos = reposQuery.data ?? EMPTY_REPOS;
  const profile = profileQuery.data;
  const includedRepoIds = useMemo(() => repos.filter((repo) => repo.selected).map((repo) => repo.id), [repos]);
  const selected = selectionTouched ? selectedRepoIds : includedRepoIds;
  const job = jobQuery.data;

  const setSelectionPreset = (ids: number[]) => {
    setSelectionTouched(true);
    setSelectedRepoIds(ids);
  };

  const toggleSelectedRepo = (id: number) => {
    setSelectionTouched(true);
    setSelectedRepoIds((current) => {
      const base = selectionTouched ? current : selected;
      return base.includes(id) ? base.filter((item) => item !== id) : [...base, id];
    });
  };

  const toggleIncludedRepo = (repo: Repository) => {
    const nextSelected = !repo.selected;
    updateRepoSelection.mutate({ id: repo.id, selected: nextSelected });
    setSelectionTouched(true);
    setSelectedRepoIds((current) => {
      const base = selectionTouched ? current : selected;
      return nextSelected
        ? Array.from(new Set([...base, repo.id]))
        : base.filter((item) => item !== repo.id);
    });
  };

  useEffect(() => {
    if (job?.status === "completed") {
      queryClient.invalidateQueries({ queryKey: ["profile"] });
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
    }
  }, [job?.status, queryClient]);

  return (
    <main className="min-h-screen">
      <TopBar />
      <div className="mx-auto grid w-full max-w-[1480px] gap-4 px-4 py-4 lg:grid-cols-[280px_1fr_360px]">
        <aside className="space-y-4">
          <IdentityPanel profile={profile} />
          <GitHubTokenPanel
            token={githubToken}
            setToken={setGithubToken}
            loading={connectToken.isPending}
            message={connectionMessage}
            accounts={accountsQuery.data ?? []}
            onConnect={() => connectToken.mutate(githubToken)}
          />
          <RepoSelector
            repos={repos}
            selected={selected}
            loading={reposQuery.isLoading}
            onToggle={toggleSelectedRepo}
            onToggleIncluded={toggleIncludedRepo}
            onSelectPreset={setSelectionPreset}
            onStart={() => startJob.mutate(selected)}
            starting={startJob.isPending}
            updatingRepoId={updateRepoSelection.variables?.id}
          />
          <JobProgress job={job} recentJobs={jobs} onSelectJob={setSelectedJobId} />
          <AgentSystemPanel agents={agentsQuery.data ?? []} loading={agentsQuery.isLoading} />
        </aside>

        <section className="space-y-4">
          <Scorecard profile={profile} />
          <Timeline profile={profile} onEvidence={setActiveEvidence} />
          <ProjectExplorer profile={profile} onEvidence={setActiveEvidence} />
        </section>

        <aside className="space-y-4">
          <SkillGraph profile={profile} />
          <Outputs profile={profile} onEvidence={setActiveEvidence} />
          <ChatPanel
            text={chatText}
            setText={setChatText}
            answer={chatAnswer}
            loading={chat.isPending}
            onAsk={() => chat.mutate(chatText)}
          />
        </aside>
      </div>
      <EvidenceDrawer evidence={activeEvidence} onClose={() => setActiveEvidence(null)} />
    </main>
  );
}

function TopBar() {
  return (
    <header className="sticky top-0 z-20 border-b border-chronos-line bg-chronos-bg/85 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-[1480px] items-center justify-between px-4">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-chronos border border-chronos-line bg-chronos-panel2">
            <BrainCircuit className="h-4 w-4 text-chronos-blue" />
          </div>
          <div>
            <div className="text-sm font-semibold">Chronos AI</div>
            <div className="text-xs text-chronos-muted">Evidence Career Memory</div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <div className="hidden items-center gap-2 rounded-chronos border border-chronos-line bg-chronos-panel2 px-3 py-2 text-sm text-chronos-muted sm:flex">
            <KeyRound className="h-4 w-4 text-chronos-blue" />
            Local token mode
          </div>
        </div>
      </div>
    </header>
  );
}

function IdentityPanel({ profile }: { profile?: CareerProfile }) {
  return (
    <Panel>
      <PanelBody>
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-chronos bg-chronos-panel2 text-sm font-semibold text-chronos-blue">
            {(profile?.user.name ?? "DE").slice(0, 2).toUpperCase()}
          </div>
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold">{profile?.user.name ?? "Demo Engineer"}</div>
            <div className="truncate text-xs text-chronos-muted">{profile?.user.email ?? "Local analysis mode"}</div>
          </div>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-2 text-xs">
          <Badge icon={<Code2 className="h-3.5 w-3.5" />} label={`${profile?.scorecard.projects ?? 0} projects`} />
          <Badge icon={<Sparkles className="h-3.5 w-3.5" />} label={`${profile?.scorecard.skills ?? 0} skills`} />
          <Badge icon={<Search className="h-3.5 w-3.5" />} label={`${profile?.scorecard.evidence ?? 0} evidence`} />
          <Badge icon={<Clock3 className="h-3.5 w-3.5" />} label={`${profile?.scorecard.years ?? 0} years`} />
        </div>
      </PanelBody>
    </Panel>
  );
}

function GitHubTokenPanel({
  token,
  setToken,
  loading,
  message,
  accounts,
  onConnect
}: {
  token: string;
  setToken: (value: string) => void;
  loading: boolean;
  message: string;
  accounts: GitHubAccount[];
  onConnect: () => void;
}) {
  return (
    <Panel>
      <PanelHeader className="flex items-center justify-between">
        <div className="text-sm font-semibold">GitHub PAT</div>
        <KeyRound className="h-4 w-4 text-chronos-blue" />
      </PanelHeader>
      <PanelBody className="space-y-3">
        <input
          type="password"
          value={token}
          onChange={(event) => setToken(event.target.value)}
          placeholder="github_pat_..."
          className="h-10 w-full rounded-chronos border border-chronos-line bg-chronos-panel2 px-3 text-sm outline-none focus:border-chronos-blue"
        />
        <Button className="w-full" variant="primary" onClick={onConnect} disabled={loading || token.trim().length < 20}>
          {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}
          Add Account
        </Button>
        {accounts.length ? (
          <div className="space-y-1">
            {accounts.map((account) => (
              <div key={account.id} className="flex items-center justify-between rounded-chronos bg-chronos-panel2 px-3 py-2 text-xs">
                <span className="truncate text-chronos-text">@{account.login}</span>
                <span className="text-chronos-muted">{account.scopes ?? "pat"}</span>
              </div>
            ))}
          </div>
        ) : null}
        {message ? <div className="rounded-chronos bg-chronos-panel2 px-3 py-2 text-xs text-chronos-muted">{message}</div> : null}
      </PanelBody>
    </Panel>
  );
}

function RepoSelector({
  repos,
  selected,
  loading,
  onToggle,
  onToggleIncluded,
  onSelectPreset,
  onStart,
  starting,
  updatingRepoId
}: {
  repos: Repository[];
  selected: number[];
  loading: boolean;
  onToggle: (id: number) => void;
  onToggleIncluded: (repo: Repository) => void;
  onSelectPreset: (ids: number[]) => void;
  onStart: () => void;
  starting: boolean;
  updatingRepoId?: number;
}) {
  const includedIds = repos.filter((repo) => repo.selected).map((repo) => repo.id);
  const newOrStaleIds = repos
    .filter((repo) => ["new", "stale", "failed"].includes(repo.analysis_status))
    .map((repo) => repo.id);

  return (
    <Panel>
      <PanelHeader className="flex items-center justify-between">
        <div className="text-sm font-semibold">Repositories</div>
        <GitBranch className="h-4 w-4 text-chronos-muted" />
      </PanelHeader>
      <PanelBody className="space-y-3">
        {loading ? <SkeletonRows /> : null}
        <div className="grid grid-cols-3 gap-2">
          <Button className="h-8 px-2 text-xs" variant="secondary" onClick={() => onSelectPreset(newOrStaleIds)} disabled={!newOrStaleIds.length}>
            New/Stale
          </Button>
          <Button className="h-8 px-2 text-xs" variant="secondary" onClick={() => onSelectPreset(includedIds)} disabled={!includedIds.length}>
            Included
          </Button>
          <Button className="h-8 px-2 text-xs" variant="secondary" onClick={() => onSelectPreset(repos.map((repo) => repo.id))} disabled={!repos.length}>
            All
          </Button>
        </div>
        <div className="max-h-[330px] space-y-2 overflow-auto pr-1">
          {repos.map((repo) => {
            const checked = selected.includes(repo.id);
            return (
              <div
                key={repo.id}
                className="rounded-chronos border border-chronos-line bg-chronos-panel2 p-3 transition hover:border-chronos-blue/70"
              >
                <div className="flex items-start gap-3">
                  <button
                    type="button"
                    onClick={() => onToggle(repo.id)}
                    aria-label={`${checked ? "Remove" : "Add"} ${repo.full_name} from this analysis run`}
                    className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border ${
                      checked ? "border-chronos-blue bg-chronos-blue" : "border-chronos-line"
                    }`}
                  >
                    {checked ? <CheckCircle2 className="h-3 w-3 text-white" /> : null}
                  </button>
                  <button type="button" onClick={() => onToggle(repo.id)} className="min-w-0 flex-1 text-left">
                    <span className="block truncate text-sm font-medium text-chronos-text">{repo.full_name}</span>
                    <span className="mt-1 line-clamp-2 block text-xs text-chronos-muted">
                      {repo.description ?? repo.language ?? "Repository ready for analysis"}
                    </span>
                    <span className="mt-2 flex gap-2 text-[11px] text-chronos-muted">
                      {repo.account_login ? <span>@{repo.account_login}</span> : null}
                      <span>{repo.language ?? "Mixed"}</span>
                      {repo.private ? <span>Private</span> : <span>Public</span>}
                      <span className={repo.analysis_status === "stale" || repo.analysis_status === "new" ? "text-chronos-amber" : "text-chronos-teal"}>
                        {repo.analysis_status}
                      </span>
                    </span>
                    {repo.last_analyzed_at ? (
                      <span className="mt-1 block text-[11px] text-chronos-muted">
                        analyzed {new Date(repo.last_analyzed_at).toLocaleDateString()}
                      </span>
                    ) : null}
                  </button>
                  <Button
                    className="h-7 shrink-0 px-2 text-xs"
                    variant={repo.selected ? "secondary" : "ghost"}
                    onClick={() => onToggleIncluded(repo)}
                    disabled={updatingRepoId === repo.id}
                    title={repo.selected ? "Included in default profile analysis" : "Excluded from default profile analysis"}
                  >
                    {updatingRepoId === repo.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : repo.selected ? "Included" : "Include"}
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
        <Button className="w-full" variant="primary" onClick={onStart} disabled={!selected.length || starting}>
          {starting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
          Analyze Selected
        </Button>
      </PanelBody>
    </Panel>
  );
}

function JobProgress({
  job,
  recentJobs,
  onSelectJob
}: {
  job?: AnalysisJob;
  recentJobs: AnalysisJob[];
  onSelectJob: (id: string) => void;
}) {
  const trace = (job?.trace ?? []).slice(-7);
  const recent = recentJobs.slice(0, 4);
  return (
    <Panel>
      <PanelHeader className="flex items-center justify-between">
        <div className="text-sm font-semibold">Analysis Job</div>
        <Activity className="h-4 w-4 text-chronos-teal" />
      </PanelHeader>
      <PanelBody>
        <div className="text-sm">{job?.message ?? "No active job"}</div>
        <div className="mt-3 h-2 overflow-hidden rounded-full bg-chronos-panel2">
          <div className="h-full bg-chronos-blue transition-all" style={{ width: `${Math.round((job?.progress ?? 0) * 100)}%` }} />
        </div>
        <div className="mt-3 text-xs text-chronos-muted">{job?.status ?? "Idle"} - {formatPercent(job?.progress ?? 0)}</div>
        {job?.repository_status ? (
          <div className="mt-3 space-y-1">
            {Object.values(job.repository_status).slice(-5).map((item) => (
              <div key={`${item.repository_id}-${item.updated_at}`} className="flex items-center justify-between rounded-chronos bg-chronos-panel2 px-3 py-2 text-xs">
                <span className="truncate text-chronos-muted">{item.full_name ?? item.repository_id}</span>
                <span className={item.status === "completed" || item.status === "reused" ? "text-chronos-teal" : "text-chronos-amber"}>
                  {item.status}
                </span>
              </div>
            ))}
          </div>
        ) : null}
        <div className="mt-3 space-y-2">
          {trace.map((item, index) => (
            <div key={`${item.message}-${item.at}-${index}`} className="rounded-chronos bg-chronos-panel2 px-3 py-2 text-xs text-chronos-muted">
              {item.type === "agent" ? (
                <div className="space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-chronos-text">{item.label ?? item.agent}</span>
                    <span className="rounded-chronos bg-[#0d1623] px-1.5 py-0.5 text-[10px] uppercase text-chronos-blue">{item.tier}</span>
                  </div>
                  <div>{agentTraceSummary(item)}</div>
                </div>
              ) : (
                item.message
              )}
            </div>
          ))}
        </div>
        {recent.length ? (
          <div className="mt-3 border-t border-chronos-line pt-3">
            <div className="mb-2 text-xs font-medium text-chronos-text">Recent</div>
            <div className="space-y-1">
              {recent.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onSelectJob(item.id)}
                  className={`flex w-full items-center justify-between gap-2 rounded-chronos px-3 py-2 text-left text-xs transition ${
                    item.id === job?.id ? "bg-chronos-blue/15 text-chronos-text" : "bg-chronos-panel2 text-chronos-muted hover:text-chronos-text"
                  }`}
                >
                  <span className="truncate">{item.message}</span>
                  <span className={item.status === "completed" ? "text-chronos-teal" : item.status === "failed" ? "text-chronos-rose" : "text-chronos-amber"}>
                    {item.status}
                  </span>
                </button>
              ))}
            </div>
          </div>
        ) : null}
      </PanelBody>
    </Panel>
  );
}

function AgentSystemPanel({ agents, loading }: { agents: AgentCatalogItem[]; loading: boolean }) {
  return (
    <Panel>
      <PanelHeader className="flex items-center justify-between">
        <div className="text-sm font-semibold">Agent System</div>
        <Bot className="h-4 w-4 text-chronos-blue" />
      </PanelHeader>
      <PanelBody className="space-y-2">
        {loading ? <SkeletonRows /> : null}
        <div className="max-h-[360px] space-y-2 overflow-auto pr-1">
          {agents.map((agent) => (
            <details key={agent.name} className="rounded-chronos border border-chronos-line bg-chronos-panel2 px-3 py-2">
              <summary className="cursor-pointer list-none">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="truncate text-xs font-medium text-chronos-text">{agent.label}</div>
                    <div className="truncate text-[11px] text-chronos-muted">{agent.prompt_file}</div>
                  </div>
                  <span className="rounded-chronos bg-[#0d1623] px-1.5 py-0.5 text-[10px] uppercase text-chronos-blue">{agent.tier}</span>
                </div>
              </summary>
              {agent.prompt ? (
                <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap border-t border-chronos-line pt-2 text-[11px] leading-5 text-chronos-muted">
                  {agent.prompt}
                </pre>
              ) : null}
            </details>
          ))}
        </div>
      </PanelBody>
    </Panel>
  );
}

function agentTraceSummary(item: AnalysisJob["trace"][number]) {
  const accepted = recordTotal(item.accepted);
  const rejected = recordTotal(item.rejected);
  const duration = typeof item.duration_ms === "number" ? ` in ${(item.duration_ms / 1000).toFixed(1)}s` : "";
  const rejectedText = rejected ? `, ${rejected} rejected` : "";
  return `${item.status}${duration}: ${accepted} accepted${rejectedText}`;
}

function recordTotal(record?: Record<string, number>) {
  return Object.values(record ?? {}).reduce((total, value) => total + Number(value ?? 0), 0);
}

function Scorecard({ profile }: { profile?: CareerProfile }) {
  const cards = [
    { label: "Years", value: profile?.scorecard.years ?? 0, icon: Clock3, color: "text-chronos-blue" },
    { label: "Projects", value: profile?.scorecard.projects ?? 0, icon: Layers3, color: "text-chronos-teal" },
    { label: "Evidence", value: profile?.scorecard.evidence ?? 0, icon: Search, color: "text-chronos-amber" },
    { label: "Advanced Skills", value: profile?.scorecard.advanced_skills ?? 0, icon: Sparkles, color: "text-chronos-rose" }
  ];
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {cards.map((card, index) => (
        <motion.div key={card.label} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: index * 0.04 }}>
          <Panel>
            <PanelBody>
              <div className="flex items-center justify-between">
                <div className="text-xs text-chronos-muted">{card.label}</div>
                <card.icon className={`h-4 w-4 ${card.color}`} />
              </div>
              <div className="mt-3 text-2xl font-semibold">{card.value}</div>
            </PanelBody>
          </Panel>
        </motion.div>
      ))}
    </div>
  );
}

function Timeline({ profile, onEvidence }: { profile?: CareerProfile; onEvidence: (evidence: Evidence) => void }) {
  const evidenceById = useEvidenceMap(profile);
  return (
    <Panel>
      <PanelHeader className="flex items-center justify-between">
        <div>
          <div className="text-sm font-semibold">Career Timeline</div>
          <div className="text-xs text-chronos-muted">Chronological events reconstructed from code history</div>
        </div>
        <GitPullRequest className="h-4 w-4 text-chronos-blue" />
      </PanelHeader>
      <PanelBody>
        <div className="space-y-3">
          {(profile?.timeline ?? []).slice(0, 8).map((event) => (
            <div key={event.id} className="grid gap-3 rounded-chronos border border-chronos-line bg-chronos-panel2 p-3 sm:grid-cols-[120px_1fr]">
              <div className="text-xs text-chronos-muted">{event.period_start?.slice(0, 7) ?? "Inferred"}</div>
              <div>
                <div className="text-sm font-semibold">{event.title}</div>
                <p className="mt-1 text-sm text-chronos-muted">{event.summary}</p>
                <EvidenceChips ids={event.evidence_ids} evidenceById={evidenceById} onEvidence={onEvidence} />
              </div>
            </div>
          ))}
          {profile && !profile.timeline.length ? <Empty label="Run analysis to populate a month-by-month timeline." /> : null}
        </div>
      </PanelBody>
    </Panel>
  );
}

function ProjectExplorer({ profile, onEvidence }: { profile?: CareerProfile; onEvidence: (evidence: Evidence) => void }) {
  const evidenceById = useEvidenceMap(profile);
  return (
    <Panel>
      <PanelHeader className="flex items-center justify-between">
        <div>
          <div className="text-sm font-semibold">Repository Explorer</div>
          <div className="text-xs text-chronos-muted">Project summaries, architecture, and owned features</div>
        </div>
        <Code2 className="h-4 w-4 text-chronos-teal" />
      </PanelHeader>
      <PanelBody className="space-y-3">
        {(profile?.projects ?? []).map((project) => (
          <article key={project.id} className="rounded-chronos border border-chronos-line bg-chronos-panel2 p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold">{project.title}</h2>
                <p className="mt-1 max-w-3xl text-sm text-chronos-muted">{project.description}</p>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {project.tech_stack.slice(0, 5).map((tech) => (
                  <span key={tech} className="rounded-chronos bg-[#0e2a34] px-2 py-1 text-xs text-[#8ee9dd]">
                    {tech}
                  </span>
                ))}
              </div>
            </div>
            <div className="mt-4 grid gap-3 lg:grid-cols-2">
              <div className="rounded-chronos bg-chronos-panel px-3 py-3">
                <div className="text-xs font-semibold text-chronos-text">Architecture</div>
                <p className="mt-1 text-sm text-chronos-muted">{project.architecture}</p>
              </div>
              <div className="rounded-chronos bg-chronos-panel px-3 py-3">
                <div className="text-xs font-semibold text-chronos-text">Contribution</div>
                <p className="mt-1 text-sm text-chronos-muted">{project.contribution}</p>
              </div>
            </div>
            <div className="mt-4 space-y-2">
              {project.achievements.slice(0, 4).map((achievement) => (
                <div key={achievement.title} className="rounded-chronos border border-chronos-line bg-chronos-panel px-3 py-3">
                  <div className="flex items-center justify-between gap-3">
                    <div className="text-sm font-medium">{achievement.title}</div>
                    <span className="rounded-chronos bg-[#2b210d] px-2 py-1 text-xs text-chronos-amber">{achievement.category}</span>
                  </div>
                  <p className="mt-1 text-sm text-chronos-muted">{achievement.summary}</p>
                  <EvidenceChips ids={achievement.evidence_ids} evidenceById={evidenceById} onEvidence={onEvidence} />
                </div>
              ))}
            </div>
          </article>
        ))}
        {profile && !profile.projects.length ? <Empty label="Analyze repositories to create project memory." /> : null}
      </PanelBody>
    </Panel>
  );
}

function SkillGraph({ profile }: { profile?: CareerProfile }) {
  const { nodes, edges } = useMemo(() => buildSkillGraph(profile), [profile]);
  return (
    <Panel>
      <PanelHeader className="flex items-center justify-between">
        <div className="text-sm font-semibold">Skill Graph</div>
        <Network className="h-4 w-4 text-chronos-rose" />
      </PanelHeader>
      <PanelBody>
        <div className="h-[260px] overflow-hidden rounded-chronos border border-chronos-line bg-[#0a0d13]">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={STABLE_NODE_TYPES}
            edgeTypes={STABLE_EDGE_TYPES}
            fitView
            nodesDraggable={false}
            nodesConnectable={false}
            zoomOnScroll={false}
          >
            <Background color="#252b38" gap={18} />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      </PanelBody>
    </Panel>
  );
}

function Outputs({ profile, onEvidence }: { profile?: CareerProfile; onEvidence: (evidence: Evidence) => void }) {
  const evidenceById = useEvidenceMap(profile);
  return (
    <Panel>
      <PanelHeader className="flex items-center justify-between">
        <div className="text-sm font-semibold">Generated Outputs</div>
        <FileText className="h-4 w-4 text-chronos-amber" />
      </PanelHeader>
      <PanelBody className="space-y-3">
        {(profile?.outputs ?? []).slice(0, 4).map((output) => (
          <div key={output.id} className="rounded-chronos bg-chronos-panel2 p-3">
            <div className="text-sm font-medium">{output.title}</div>
            <pre className="mt-2 max-h-28 overflow-auto whitespace-pre-wrap text-xs leading-5 text-chronos-muted">
              {renderOutput(output.content)}
            </pre>
            <EvidenceChips ids={output.evidence_ids.slice(0, 4)} evidenceById={evidenceById} onEvidence={onEvidence} />
          </div>
        ))}
        {profile && !profile.outputs.length ? <Empty label="Outputs appear after an analysis job completes." /> : null}
      </PanelBody>
    </Panel>
  );
}

function ChatPanel({
  text,
  setText,
  answer,
  loading,
  onAsk
}: {
  text: string;
  setText: (value: string) => void;
  answer: string;
  loading: boolean;
  onAsk: () => void;
}) {
  return (
    <Panel>
      <PanelHeader className="flex items-center justify-between">
        <div className="text-sm font-semibold">AI Chat</div>
        <Bot className="h-4 w-4 text-chronos-blue" />
      </PanelHeader>
      <PanelBody className="space-y-3">
        <textarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          className="min-h-20 w-full resize-none rounded-chronos border border-chronos-line bg-chronos-panel2 p-3 text-sm outline-none focus:border-chronos-blue"
        />
        <Button variant="primary" className="w-full" onClick={onAsk} disabled={loading || !text.trim()}>
          {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <MessageSquareText className="h-4 w-4" />}
          Ask Chronos
        </Button>
        {answer ? <div className="rounded-chronos bg-chronos-panel2 p-3 text-sm leading-6 text-chronos-muted">{answer}</div> : null}
      </PanelBody>
    </Panel>
  );
}

function EvidenceDrawer({ evidence, onClose }: { evidence: Evidence | null; onClose: () => void }) {
  if (!evidence) return null;
  return (
    <div className="fixed inset-0 z-30 bg-black/50" onClick={onClose}>
      <motion.aside
        initial={{ x: 420 }}
        animate={{ x: 0 }}
        exit={{ x: 420 }}
        onClick={(event) => event.stopPropagation()}
        className="ml-auto h-full w-full max-w-[420px] border-l border-chronos-line bg-chronos-panel p-4 shadow-glow"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="text-xs uppercase tracking-wide text-chronos-muted">{evidence.kind}</div>
            <h2 className="mt-1 text-lg font-semibold">{evidence.title}</h2>
          </div>
          <Button variant="ghost" onClick={onClose}>Close</Button>
        </div>
        <p className="mt-4 text-sm leading-6 text-chronos-muted">{evidence.summary}</p>
        <div className="mt-4 space-y-2 text-sm">
          {evidence.file_path ? <InfoRow label="File" value={evidence.file_path} /> : null}
          {evidence.commit_sha ? <InfoRow label="Commit" value={evidence.commit_sha.slice(0, 12)} /> : null}
          <InfoRow label="Evidence" value={evidence.id} />
        </div>
        {evidence.memory_terms?.length ? (
          <div className="mt-4 flex flex-wrap gap-2">
            {evidence.memory_terms.slice(0, 12).map((term) => (
              <span key={term} className="rounded-full border border-chronos-line px-2 py-1 text-xs text-chronos-muted">
                {term}
              </span>
            ))}
          </div>
        ) : null}
        {evidence.url ? (
          <a href={evidence.url} target="_blank" rel="noreferrer" className="mt-4 inline-flex items-center gap-2 text-sm text-chronos-blue">
            Open source evidence <ExternalLink className="h-3.5 w-3.5" />
          </a>
        ) : null}
        {evidence.snippet ? (
          <pre className="mt-4 max-h-[420px] overflow-auto rounded-chronos border border-chronos-line bg-chronos-bg p-3 text-xs leading-5 text-chronos-muted">
            {evidence.snippet}
          </pre>
        ) : null}
      </motion.aside>
    </div>
  );
}

function EvidenceChips({
  ids,
  evidenceById,
  onEvidence
}: {
  ids: string[];
  evidenceById: Map<string, Evidence>;
  onEvidence: (evidence: Evidence) => void;
}) {
  return (
    <div className="mt-2 flex flex-wrap gap-1.5">
      {ids.slice(0, 5).map((id) => {
        const evidence = evidenceById.get(id);
        return (
          <button
            key={id}
            onClick={() => evidence && onEvidence(evidence)}
            className="rounded-chronos border border-chronos-line bg-[#0d1623] px-2 py-1 text-[11px] text-chronos-blue transition hover:border-chronos-blue"
          >
            {shortEvidence(id)}
          </button>
        );
      })}
    </div>
  );
}

function Badge({ icon, label }: { icon: React.ReactNode; label: string }) {
  return (
    <div className="flex items-center gap-1.5 rounded-chronos bg-chronos-panel2 px-2 py-1.5 text-chronos-muted">
      {icon}
      <span>{label}</span>
    </div>
  );
}

function Empty({ label }: { label: string }) {
  return <div className="rounded-chronos border border-dashed border-chronos-line p-4 text-sm text-chronos-muted">{label}</div>;
}

function SkeletonRows() {
  return (
    <div className="space-y-2">
      {[0, 1, 2].map((item) => (
        <div key={item} className="h-16 animate-pulse rounded-chronos bg-chronos-panel2" />
      ))}
    </div>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="grid grid-cols-[80px_1fr] gap-3 rounded-chronos bg-chronos-panel2 px-3 py-2">
      <div className="text-chronos-muted">{label}</div>
      <div className="break-all text-chronos-text">{value}</div>
    </div>
  );
}

function useEvidenceMap(profile?: CareerProfile) {
  return useMemo(() => new Map((profile?.evidence ?? []).map((item) => [item.id, item])), [profile]);
}

function buildSkillGraph(profile?: CareerProfile): { nodes: Node[]; edges: Edge[] } {
  const skills = (profile?.skills ?? []).slice(0, 10);
  const projects = (profile?.projects ?? []).slice(0, 4);
  const nodes: Node[] = [
    {
      id: "career",
      data: { label: "Career Memory" },
      position: { x: 120, y: 90 },
      style: { borderColor: "#2f8cff", background: "#0d1623" }
    }
  ];
  const edges: Edge[] = [];
  projects.forEach((project, index) => {
    nodes.push({
      id: project.id,
      data: { label: project.title.split("/").pop() },
      position: { x: 20 + index * 95, y: 10 },
      style: { borderColor: "#16c7b7" }
    });
    edges.push({ id: `career-${project.id}`, source: "career", target: project.id });
  });
  skills.forEach((skill, index) => {
    nodes.push({
      id: skill.id,
      data: { label: skill.name },
      position: { x: 10 + (index % 5) * 80, y: 170 + Math.floor(index / 5) * 52 },
      style: { borderColor: skill.level === "Advanced" ? "#f5b84b" : "#252b38" }
    });
    edges.push({ id: `career-${skill.id}`, source: "career", target: skill.id });
  });
  if (!skills.length && !projects.length) {
    nodes.push({
      id: "empty",
      data: { label: "Run analysis" },
      position: { x: 125, y: 175 },
      style: { borderColor: "#252b38" }
    });
    edges.push({ id: "career-empty", source: "career", target: "empty" });
  }
  return { nodes, edges };
}

function renderOutput(content: unknown) {
  if (Array.isArray(content)) {
    return content
      .map((item) => {
        if (typeof item === "string") return item;
        if (typeof item === "object" && item && "text" in item) return String((item as { text: string }).text);
        return JSON.stringify(item, null, 2);
      })
      .join("\n\n");
  }
  if (typeof content === "object") return JSON.stringify(content, null, 2);
  return String(content ?? "");
}
