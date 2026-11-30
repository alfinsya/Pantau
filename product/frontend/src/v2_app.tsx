import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import {
  Radar,
  Activity,
  LogOut,
  Menu,
  Database,
  Layers,
  ChartNoAxesCombined,
  BrainCircuit,
  ShieldCheck,
  Users,
  Settings,
  Plus,
  ArrowUpRight,
  LayoutGrid,
  FolderKanban,
  Workflow,
  Sparkles,
  PanelsTopLeft,
  CircleUserRound,
  X,
} from "lucide-react";
import { api, ApiError, type Identity, type Workspace } from "./api";
import type { Summary } from "./v2_charts";
import { Dialog } from "./ui";
import type { WidgetLayout } from "./dashboard_layout";
import type { ChartSpec } from "./visualization_studio";
import "./v2_app.css";
import { ModelConfiguration } from "./model_configuration";
import { ModelComparison } from "./model_comparison";
import { InsightHistory } from "./insight_history";
import { GlobalSearch } from "./global_search";
import { MlSchedules } from "./ml_schedules";
const SocialAnalytics = lazy(() => import("./social_analytics").then(module => ({default: module.SocialAnalytics})));
const EdaStudio = lazy(() =>
  import("./data_studio").then((m) => ({ default: m.EdaStudio })),
);
const PreparationStudio = lazy(() =>
  import("./data_studio").then((m) => ({ default: m.PreparationStudio })),
);
const DatasetGeography = lazy(() =>
  import("./dataset_geography").then((m) => ({ default: m.DatasetGeography })),
);
const DatasetTools = lazy(() =>
  import("./dataset_tools").then((m) => ({ default: m.DatasetTools })),
);
const SourceStudio = lazy(() =>
  import("./connectors").then((m) => ({ default: m.SourceStudio })),
);
const AccountSessions = lazy(() =>
  import("./account_sessions").then((m) => ({ default: m.AccountSessions })),
);
const AnalystAssistant = lazy(() =>
  import("./ai_assistant").then((m) => ({ default: m.AnalystAssistant })),
);
const DashboardLayout = lazy(() =>
  import("./dashboard_layout").then((m) => ({ default: m.DashboardLayout })),
);
const DashboardChartEditor = lazy(() =>
  import("./dashboard_chart_editor").then((module) => ({
    default: module.DashboardChartEditor,
  })),
);
const VisualizationStudio = lazy(() =>
  import("./visualization_studio").then((m) => ({
    default: m.VisualizationStudio,
  })),
);
const WorkflowStudio = lazy(() =>
  import("./workflows").then((m) => ({ default: m.WorkflowStudio })),
);
const SystemMonitoring = lazy(() =>
  import("./monitoring").then((m) => ({ default: m.SystemMonitoring })),
);
const ProjectSettingsEditor = lazy(() =>
  import("./project_settings_v2").then((m) => ({
    default: m.ProjectSettingsEditor,
  })),
);
const ScenarioStudio = lazy(() =>
  import("./scenarios").then((m) => ({ default: m.ScenarioStudio })),
);
const SentimentStudio = lazy(() =>
  import("./sentiment_studio").then((m) => ({ default: m.SentimentStudio })),
);
const Charts = lazy(() =>
  import("./v2_charts").then((m) => ({ default: m.DatasetCharts })),
);
const SingleChart = lazy(() =>
  import("./v2_charts").then((m) => ({ default: m.V2Chart })),
);
type Project = { id: string; name: string; timezone: string };
type Dataset = {
  id: string;
  name: string;
  is_synthetic: boolean;
  source_type: string;
  revision_id: string;
  version: number;
  row_count: number;
  columns: string[];
  provenance: Record<string, unknown>;
};
type Records = {
  revision_id: string;
  columns: string[];
  total: number;
  page: number;
  items: { row_number: number; data: Record<string, unknown> }[];
};
type Run = {
  id: string;
  kind: string;
  status: string;
  error_code: string | null;
  result: {
    algorithm: string;
    metrics: Record<string, unknown>;
    is_synthetic: boolean;
    predictions?: {
      date: string;
      value: number;
      lower?: number;
      upper?: number;
    }[];
    history?: { date: string; value: number }[];
    limitations?: string[];
  } | null;
  config?: { forecast_metric?: string };
};
type Provider = {
  id: string;
  name: string;
  model_id: string;
  enabled: boolean;
  base_url: string;
  configuration?: Record<string, unknown>;
  has_api_key?: boolean;
};
type User = {
  subject: string;
  display_name: string;
  username: string;
  email: string;
  application_role: "ADMIN" | "USER";
  active: boolean;
  must_change_password: boolean;
  total_projects: number;
  last_login: string | null;
};
type Dashboard = {
  id: string;
  title: string;
  version: number;
  configuration: {
    dataset_id: string;
    revision_id: string;
    widgets: string[];
    layout?: WidgetLayout[];
    chart_specs?: Record<string, ChartSpec>;
    forecast_run_ids?: string[];
    text_content?: string;
    filters?: Record<string, string>;
  };
};
function useRemote<T>(url: string, nonce = 0) {
  const key = JSON.stringify([url, nonce]);
  const [state, State] = useState<{ key: string; data: T | null; error: string; loading: boolean }>({ key: "", data: null, error: "", loading: false });
  useEffect(() => {
    State({ key, data: null, error: "", loading: !!url });
    if (!url) return;
    const c = new AbortController();
    api<T>(url, { signal: c.signal })
      .then((x) => {
        if (!c.signal.aborted) State({ key, data: x, error: "", loading: false });
      })
      .catch((e) => {
        if (!c.signal.aborted)
          State({ key, data: null, error: e instanceof ApiError ? e.message : "Permintaan gagal.", loading: false });
      });
    return () => c.abort();
  }, [key, url]);
  // Never expose a response from the previous workspace or refresh generation,
  // including the render before the effect has aborted its pending request.
  return state.key === key ? state : { data: null, error: "", loading: !!url };
}
const sections = [
  ["overview", "Overview", ChartNoAxesCombined],
  ["projects", "Proyek", Layers],
  ["datasets", "Datasets", Database],
  ["sources", "Data Sources", Database],
  ["listening", "Social Listening", Radar],
  ["prepare", "Data Preparation", Settings],
  ["pipelines", "Data Pipelines", Layers],
  ["analytics", "Analisis Dataset", ChartNoAxesCombined],
  ["sentiment", "Sentiment & Mentions", Radar],
  ["eda", "Exploratory Data Analysis", ChartNoAxesCombined],
  ["geography", "Geospatial Analytics", ChartNoAxesCombined],
  ["visualizations", "Visualization Studio", ChartNoAxesCombined],
  ["scenarios", "Scenario Analysis", Layers],
  ["ml", "ML Studio", BrainCircuit],
  ["dashboards", "Dashboard Builder", Layers],
  ["reports", "Reports", Layers],
  ["alerts", "Monitoring Alerts", Radar],
  ["insight", "AI Insights", BrainCircuit],
  ["assistant", "AI Assistant", BrainCircuit],
  ["profile", "Profil Saya", Users],
] as const;
const adminSections = [
  ["admin-system", "System Monitoring", Activity],
  ["admin-usage", "AI Usage Monitoring", BrainCircuit],
  ["admin-connectors", "Global Data Source Settings", Database],
  ["admin-users", "User Management", Users],
  ["admin-ai", "AI Model Settings", BrainCircuit],
  ["admin-activity", "Activity Logs", ShieldCheck],
] as const;
const navigationGroups = [
  { label: "Workspace", icon: LayoutGrid, items: ["overview", "projects"] },
  { label: "Data management", icon: Database, items: ["sources", "datasets", "prepare", "pipelines"] },
  { label: "Social intelligence", icon: Radar, items: ["listening", "sentiment"] },
  { label: "Analytics studio", icon: ChartNoAxesCombined, items: ["analytics", "eda", "geography", "visualizations", "scenarios"] },
  { label: "Machine learning", icon: BrainCircuit, items: ["ml"] },
  { label: "AI intelligence", icon: Sparkles, items: ["assistant", "insight"] },
  { label: "Publication", icon: PanelsTopLeft, items: ["dashboards", "reports", "alerts"] },
  { label: "Settings", icon: Settings, items: ["profile"] },
] as const;
const sectionDescriptions: Record<string, string> = {
  overview: "Lihat gambaran data dan perkembangan percakapan Anda.",
  projects: "Atur ruang kerja, proyek, dan akses tim Anda.",
  datasets: "Kelola, tinjau, dan siapkan dataset untuk dianalisis.",
  sources: "Hubungkan sumber data dan pantau sinkronisasi.",
  listening: "Pantau percakapan dari sumber yang terhubung ke proyek Anda.",
  sentiment: "Pahami sentimen, percakapan, dan perubahan dari waktu ke waktu.",
  analytics: "Jelajahi metrik dan pola dalam dataset terpilih.",
  dashboards: "Susun visualisasi dan bagikan cerita dari data Anda.",
  insight: "Temukan wawasan yang didukung data dan konteks analisis.",
};
export function V2App({
  identity,
  onLogout,
}: {
  identity: Identity;
  onLogout: () => void;
}) {
  const navigate = useNavigate(),
    location = useLocation(),
    section = location.pathname.split("/")[3] || "overview";
  const [nonce, N] = useState(0),
    [insightHistoryNonce, InsightHistoryNonce] = useState(0),
    [workspace, W] = useState(""),
    [project, P] = useState(""),
    [dataset, D] = useState(""),
    [page, Page] = useState(1),
    [query, Q] = useState(""),
    [datasetFind, DatasetFind] = useState(""),
    [projectFind, ProjectFind] = useState(""),
    [search, S] = useState(""),
    [sentiment, T] = useState(""),
    [socialDrill, SocialDrill] = useState<{label: string; sequence: number}>({label: "", sequence: 0}),
    [mobile, M] = useState(false),
    [notice, Notice] = useState(""),
    [busy, B] = useState(false);
  const [userSearch, US] = useState(""),
    [userRole, UR] = useState(""),
    [userActive, UA] = useState(""),
    [userPage, UP] = useState(1),
    [theme, Theme] = useState("light"),
    [collapsed, Collapse] = useState(false);
  const [openGroup, OpenGroup] = useState<string | null>(null);
  const preferences = useRemote<{ theme: string }>("/v1/auth/preferences");
  useEffect(() => {
    if (preferences.data) Theme(preferences.data.theme);
  }, [preferences.data]);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const spaces = useRemote<Workspace[]>("/v1/workspaces", nonce);
  const projects = useRemote<Project[]>(
    workspace ? `/v1/projects?workspace_id=${workspace}` : "",
    nonce,
  );
  const datasets = useRemote<Dataset[]>(
    project ? `/v1/projects/${project}/datasets` : "",
    nonce,
  );
  const selected = datasets.data?.find((d) => d.id === dataset);
  const sentimentAccess = useRemote<{ effective_role: string }>(
    project && section === "sentiment" ? `/v1/projects/${project}/access` : "",
    nonce,
  );
  const [board, Board] = useState<Dashboard | null>(null);
  const [layout, Layout] = useState<WidgetLayout[]>([]),
    [boardSentiment, BS] = useState(""),
    [boardPlatform, BP] = useState("");
  const [boardDateFrom, BoardDateFrom] = useState(""),
    [boardDateTo, BoardDateTo] = useState("");
  const [chartSpecs, ChartSpecs] = useState<Record<string, ChartSpec>>({});
  const [dashboardText, DashboardText] = useState("");
  const [recordSort, RecordSort] = useState(""),
    [recordSortType, RecordSortType] = useState("text"),
    [recordDescending, RecordDescending] = useState(false),
    [recordField, RecordField] = useState(""),
    [recordValue, RecordValue] = useState(""),
    [recordFilter, RecordFilter] = useState<{
      field: string;
      value: string;
    } | null>(null);
  const [forecastRunIds, ForecastRunIds] = useState<string[]>([]);
  const [mlNonce, MlNonce] = useState(0);
  const activeRevision =
    section === "dashboards" && board?.configuration.dataset_id === dataset
      ? board.configuration.revision_id
      : selected?.revision_id;
  const base =
    project && dataset && selected
      ? `/v1/projects/${project}/datasets/${dataset}`
      : "";
  const summary = useRemote<Summary>(
    base
      ? base +
          `/analytics?revision_id=${activeRevision ?? ""}${["overview", "analytics"].includes(section) && sentiment ? "&sentiment=" + encodeURIComponent(sentiment) : ""}${section === "dashboards" ? (boardSentiment ? "&sentiment=" + encodeURIComponent(boardSentiment) : "") + (boardPlatform ? "&platform=" + encodeURIComponent(boardPlatform) : "") + (boardDateFrom ? "&date_from=" + boardDateFrom : "") + (boardDateTo ? "&date_to=" + boardDateTo : "") : ""}`
      : "",
    nonce,
  );
  const rows = useRemote<Records>(
    base && section === "datasets"
      ? base +
          `/records?revision_id=${selected?.revision_id ?? ""}&page=${page}&limit=20&search=${encodeURIComponent(query)}&sort_type=${recordSortType}&descending=${recordDescending}${recordSort ? "&sort=" + encodeURIComponent(recordSort) : ""}${recordFilter ? "&filter_column=" + encodeURIComponent(recordFilter.field) + "&filter_value=" + encodeURIComponent(recordFilter.value) : ""}`
      : "",
    nonce,
  );
  const runs = useRemote<Run[]>(
    project && ["overview", "ml", "dashboards"].includes(section)
      ? `/v1/projects/${project}/ml-runs`
      : "",
    nonce + mlNonce,
  );
  const models = useRemote<Provider[]>(
    section === "insight" ? "/v1/ai-models" : "",
    nonce,
  );
  const boards = useRemote<Dashboard[]>(
    project && ["overview", "dashboards"].includes(section)
      ? `/v1/projects/${project}/dashboards`
      : "",
    nonce,
  );
  const users = useRemote<User[]>(
    identity.application_role === "ADMIN" && section === "admin-users"
      ? `/v1/admin/users?limit=20&search=${encodeURIComponent(userSearch)}&page=${userPage}&role=${userRole}${userActive ? "&active=" + userActive : ""}`
          .replace("&role=&", "&")
          .replace(/&role=$/, "")
      : "",
    nonce,
  );
  const userSummary = useRemote<{
    total: number;
    active: number;
    inactive: number;
    admins: number;
  }>(
    identity.application_role === "ADMIN" && section === "admin-users"
      ? "/v1/admin/users-summary"
      : "",
    nonce,
  );
  const providers = useRemote<Provider[]>(
    identity.application_role === "ADMIN" && section === "admin-ai"
      ? "/v1/admin/ai-providers"
      : "",
    nonce,
  );
  const events = useRemote<{ id: string; event: string; created_at: string }[]>(
    identity.application_role === "ADMIN" && section === "admin-activity"
      ? "/v1/admin/activity"
      : "",
    nonce,
  );
  const [workspaceName, WN] = useState(""),
    [projectName, PN] = useState(""),
    [upload, U] = useState<File | null>(null),
    [rights, R] = useState(false),
    [column, C] = useState(""),
    [operation, O] = useState("remove_duplicates"),
    [rename, Rename] = useState(""),
    [statsColumn, SC] = useState(""),
    [stats, ST] = useState<Record<string, unknown> | null>(null);
  const [kind, K] = useState("forecast"),
    [algorithm, Algorithm] = useState(""),
    [parameters, Parameters] = useState("{}"),
    [validation, Validation] = useState("holdout"),
    [tune, Tune] = useState(false),
    [target, Target] = useState(""),
    [features, Features] = useState(""),
    [horizon, H] = useState(7);
  const [testFraction, TestFraction] = useState(0.25),
    [folds, Folds] = useState(3),
    [randomSeed, RandomSeed] = useState(42);
  const [forecastDate, ForecastDate] = useState("published_at"),
    [forecastMetric, ForecastMetric] = useState(""),
    [forecastField, ForecastField] = useState(""),
    [forecastValue, ForecastValue] = useState("");
  const [resetUser, ResetUser] = useState<User | null>(null),
    [editUser, EditUser] = useState<User | null>(null),
    [resetPassword, ResetPassword] = useState(""),
    [predictionInput, PI] = useState(""),
    [prediction, Prediction] = useState<{
      id: string;
      values: unknown[];
    } | null>(null);
  const [newUser, NU] = useState({
    name: "",
    username: "",
    email: "",
    password: "",
    application_role: "USER",
  });
  const [provider, Provider] = useState({
      name: "ModelHub",
      base_url: "https://api-modelhub.aiplayground.id/v1",
      model_id: "sumopod/deepseek-v4.1-flash:netra",
      api_key: "",
      enabled: false,
    }),
    [model, Model] = useState(""),
    [insight, Insight] = useState("");
  const [dashboardTitle, DT] = useState("Dashboard analitik"),
    [widgets, Widgets] = useState(["kpi", "trend", "sentiment", "platform"]);
  useEffect(() => {
    if (spaces.data) W((current) => spaces.data!.some((space) => space.id === current) ? current : spaces.data![0]?.id ?? "");
  }, [spaces.data]);
  const shared = new URLSearchParams(location.search),
    sharedWorkspace = shared.get("workspace"),
    sharedProject = shared.get("project"),
    sharedDataset = shared.get("dataset"),
    sharedBoard = shared.get("dashboard");
  const appliedShare = useRef("");
  useEffect(() => {
    if (!location.search) appliedShare.current = "";
  }, [location.search]);
  useEffect(() => {
    if (
      sharedWorkspace &&
      spaces.data?.some((w) => w.id === sharedWorkspace) &&
      appliedShare.current !== location.search
    )
      W(sharedWorkspace);
  }, [spaces.data, location.search]);
  useEffect(() => {
    if (
      sharedProject &&
      projects.data?.some((p) => p.id === sharedProject) &&
      appliedShare.current !== location.search
    )
      P(sharedProject);
  }, [projects.data, location.search]);
  useEffect(() => {
    if (
      sharedDataset &&
      datasets.data?.some((item) => item.id === sharedDataset) &&
      appliedShare.current !== location.search
    ) {
      D(sharedDataset);
      appliedShare.current = location.search;
    }
  }, [datasets.data, location.search]);
  useEffect(() => {
    if (!sharedBoard || appliedShare.current === location.search) return;
    const b = boards.data?.find((b) => b.id === sharedBoard);
    if (!b) return;
    Board(b);
    D(b.configuration.dataset_id);
    DT(b.title);
    Widgets(b.configuration.widgets);
    Layout(b.configuration.layout ?? []);
    ChartSpecs(b.configuration.chart_specs ?? {});
    ForecastRunIds(b.configuration.forecast_run_ids ?? []);
    DashboardText(b.configuration.text_content ?? "");
    BS(b.configuration.filters?.sentiment ?? "");
    BP(b.configuration.filters?.platform ?? "");
    BoardDateFrom(b.configuration.filters?.date_from ?? "");
    BoardDateTo(b.configuration.filters?.date_to ?? "");
    appliedShare.current = location.search;
  }, [boards.data, location.search]);
  useEffect(() => {
    P("");
    D("");
    Page(1);
    T("");
    Board(null);
  }, [workspace]);
  useEffect(() => {
    if (projects.data) P((current) => projects.data!.some((project) => project.id === current) ? current : projects.data![0]?.id ?? "");
  }, [projects.data]);
  useEffect(() => {
    D("");
    Page(1);
    T("");
    ST(null);
    Board(null);
    Insight("");
    ChartSpecs({});
    ForecastRunIds([]);
    DashboardText("");
  }, [project]);
  useEffect(() => {
    if (datasets.data) D((current) => datasets.data!.some((dataset) => dataset.id === current) ? current : datasets.data![0]?.id ?? "");
  }, [datasets.data]);
  useEffect(() => {
    ST(null);
    Page(1);
    Insight("");
    SocialDrill({label: "", sequence: 0});
    RecordSort("");
    RecordFilter(null);
    RecordField("");
    RecordValue("");
  }, [dataset]);
  const previousRevision = useRef("");
  useEffect(() => {
    if (!selected?.revision_id) return;
    if (
      previousRevision.current &&
      previousRevision.current !== selected.revision_id
    ) {
      ST(null);
      Insight("");
      Page(1);
    }
    previousRevision.current = selected.revision_id;
  }, [selected?.revision_id]);
  useEffect(() => {
    const timer = setTimeout(() => {
      Q(search);
      Page(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [search]);
  useEffect(() => {
    if (
      section !== "ml" ||
      !runs.data?.some((r) => ["queued", "running"].includes(r.status))
    )
      return;
    const timer = setTimeout(() => N((n) => n + 1), 2000);
    return () => clearTimeout(timer);
  }, [runs.data, section]);
  async function action(
    task: () => Promise<unknown>,
    success = "Perubahan disimpan.",
  ) {
    B(true);
    Notice("");
    try {
      await task();
      Notice(success);
      N((n) => n + 1);
    } catch (e) {
      Notice(e instanceof ApiError ? e.message : "Permintaan gagal.");
    } finally {
      B(false);
    }
  }
  async function logout() {
    await action(async () => {
      await api("/v1/session", { method: "DELETE" });
      onLogout();
      navigate("/login");
    });
  }
  function downloadInference() {
    if (!prediction) return;
    const blob = new Blob(
      [
        JSON.stringify(
          { run_id: prediction.id, predictions: prediction.values },
          null,
          2,
        ),
      ],
      { type: "application/json" },
    );
    const url = URL.createObjectURL(blob),
      link = document.createElement("a");
    link.href = url;
    link.download = `pantau-inference-${prediction.id}.json`;
    link.click();
    URL.revokeObjectURL(url);
  }
  function goTo(target: string, extras?: Record<string, string>) {
    const params = new URLSearchParams();
    if (workspace) params.set("workspace", workspace);
    if (project) params.set("project", project);
    if (dataset && !extras?.dashboard) params.set("dataset", dataset);
    for (const [key, value] of Object.entries(extras ?? {})) params.set(key, value);
    navigate(`/app/v2/${target}${params.size ? `?${params}` : ""}`);
    M(false);
    Notice("");
  }
  const nav = (
    <>
      <button className="v2-sidebar-close" aria-label="Tutup navigasi" onClick={() => M(false)}><X size={20} /></button>
      <div className="v2-brand"><span className="v2-brand-mark"><Radar size={21} /></span><span className="v2-brand-copy"><span className="v2-brand-name">pantau<span className="v2-brand-period">.</span></span><small>INTELLIGENCE PLATFORM</small></span></div>
      <div className="v2-sidebar-context"><span className="v2-context-icon"><FolderKanban size={17} /></span><span><small>RUANG KERJA</small><strong>{spaces.data?.find((space) => space.id === workspace)?.name || "Pilih workspace"}</strong></span></div>
      <p className="v2-sidebar-label">NAVIGASI</p>
      <nav aria-label="Navigasi Pantau V2">
        {navigationGroups.map((group) => (
          <div className="v2-nav-group" key={group.label}
            onPointerEnter={(event) => { if (event.pointerType === "mouse") OpenGroup(group.label); }}
            onPointerLeave={(event) => { if (event.pointerType === "mouse") OpenGroup((current) => current === group.label ? null : current); }}
            onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget) && !event.currentTarget.matches(":hover")) OpenGroup((current) => current === group.label ? null : current); }}
            onKeyDown={(event) => { if (event.key === "Escape") { event.currentTarget.querySelector<HTMLButtonElement>(".v2-nav-group-toggle")?.focus(); OpenGroup(null); } }}>
            <button className={`v2-nav-group-toggle${(group.items as readonly string[]).includes(section) ? " current-group" : ""}`}
              aria-expanded={openGroup === group.label}
              onFocus={(event) => { if (event.currentTarget.matches(":focus-visible")) OpenGroup(group.label); }}
              onClick={() => OpenGroup((current) => current === group.label ? null : group.label)}>
              <group.icon size={18} strokeWidth={1.8} aria-hidden="true" /><span>{group.label}</span>
            </button>
            {openGroup === group.label && <div className="v2-submenu">{group.items.map((item) => {
              const entry = sections.find(([id]) => id === item);
              if (!entry) return null;
              const [id, label, Icon] = entry;
              return <button key={id} className={section === id ? "active" : ""}
                aria-current={section === id ? "page" : undefined} onClick={() => goTo(id)}>
                <Icon size={17} />{label}
              </button>;
            })}</div>}
          </div>
        ))}
        {identity.application_role === "ADMIN" && (
          <div className="v2-nav-group"
            onPointerEnter={(event) => { if (event.pointerType === "mouse") OpenGroup("Administration"); }}
            onPointerLeave={(event) => { if (event.pointerType === "mouse") OpenGroup((current) => current === "Administration" ? null : current); }}
            onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget) && !event.currentTarget.matches(":hover")) OpenGroup((current) => current === "Administration" ? null : current); }}
            onKeyDown={(event) => { if (event.key === "Escape") { event.currentTarget.querySelector<HTMLButtonElement>(".v2-nav-group-toggle")?.focus(); OpenGroup(null); } }}>
            <button className={`v2-nav-group-toggle${section.startsWith("admin") ? " current-group" : ""}`}
              aria-expanded={openGroup === "Administration"}
              onFocus={(event) => { if (event.currentTarget.matches(":focus-visible")) OpenGroup("Administration"); }}
              onClick={() => OpenGroup((current) => current === "Administration" ? null : "Administration")}>
              <ShieldCheck size={18} strokeWidth={1.8} aria-hidden="true" /><span>Administration</span>
            </button>
            {openGroup === "Administration" && <div className="v2-submenu">{adminSections.map(([id, label, Icon]) => (
              <button key={id} className={section === id ? "active" : ""} aria-current={section === id ? "page" : undefined} onClick={() => goTo(id)}>
                <Icon size={17} />{label}
              </button>
            ))}</div>}
          </div>
        )}
      </nav>
      <div className="v2-sidebar-footer"><a className="v2-legacy" href="/app/projects"><Workflow size={16} aria-hidden="true" /><span>Modul klasik<small>Mention, snapshot & laporan</small></span></a><div className="v2-sidebar-profile"><CircleUserRound size={18} aria-hidden="true" /><span><strong>{identity.display_name}</strong><small>{identity.application_role === "ADMIN" ? "Administrator" : "Anggota workspace"}</small></span></div></div>
    </>
  );
  const title =
    [...sections, ...adminSections].find((x) => x[0] === section)?.[1] ??
    "Pantau";
  return (
    <div
      className={
        "v2-app" +
        (theme === "dark" ? " dark" : "") +
        (collapsed ? " sidebar-collapsed" : "")
      }
    >
      {mobile && <button className="v2-mobile-backdrop" aria-label="Tutup navigasi" onClick={() => M(false)} />}
      <aside className={mobile ? "v2-sidebar open" : "v2-sidebar"}>{nav}</aside>
      <div className="v2-main">
        <header className="v2-topbar">
          <button
            className="icon-button"
            aria-label={mobile ? "Tutup navigasi" : "Buka navigasi"}
            aria-expanded={mobile}
            onClick={() => M(!mobile)}
          >
            <Menu size={19} />
          </button>
          <button
            className="v2-desktop-toggle secondary-button"
            aria-label={collapsed ? "Tampilkan sidebar" : "Ringkas sidebar"}
            aria-expanded={!collapsed}
            onClick={() => Collapse(!collapsed)}
          >
            <Menu size={19} />
          </button>
          <div className="v2-account"><span className="v2-avatar" aria-hidden="true">{identity.display_name.trim().charAt(0).toUpperCase()}</span><span><strong>{identity.display_name}</strong><small>{identity.application_role ?? "USER"}</small></span></div>
          <GlobalSearch
            onSelect={(item) => {
              const params = new URLSearchParams({
                workspace: item.workspace_id,
              });
              if (item.project_id) params.set("project", item.project_id);
              if (item.kind === "dataset") params.set("dataset", item.id);
              if (item.kind === "dashboard") params.set("dashboard", item.id);
              navigate(
                `/app/v2/${item.kind === "dataset" ? "datasets" : item.kind === "dashboard" ? "dashboards" : "projects"}?${params}`,
              );
            }}
          />
          <button
            className="secondary-button"
            onClick={() =>
              void action(async () => {
                const next = theme === "light" ? "dark" : "light";
                await api("/v1/auth/preferences", {
                  method: "PUT",
                  body: JSON.stringify({ theme: next, locale: "id" }),
                });
                Theme(next);
              })
            }
          >
            {theme === "light" ? "Tema gelap" : "Tema terang"}
          </button>
          <button className="secondary-button" onClick={() => void logout()}>
            <LogOut size={16} /> Keluar
          </button>
        </header>
        <main className="v2-content">
          <div className="v2-heading">
            <div>
              <span className="eyebrow dark">WORKSPACE / {title.toUpperCase()}</span>
              <h1>{title}</h1>
              <p>{sectionDescriptions[section] ?? "Kelola dan jelajahi informasi pada proyek Anda."}</p>
            </div>
            <button
              className="secondary-button"
              disabled={busy}
              onClick={() => N((n) => n + 1)}
            >
              Muat ulang
            </button>
          </div>
          <div className="v2-selectors v2-context-selectors">
            <label>
              Workspace
              <select
                aria-label="Workspace V2"
                value={workspace}
                onChange={(e) => W(e.target.value)}
              >
                <option value="">Pilih workspace</option>
                {spaces.data?.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Proyek
              <select
                aria-label="Proyek V2"
                value={project}
                onChange={(e) => P(e.target.value)}
              >
                <option value="">Pilih proyek</option>
                {projects.data?.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            {!section.startsWith("admin") && (
              <label>
                Dataset
                <select
                  aria-label="Dataset V2"
                  value={dataset}
                  onChange={(e) => D(e.target.value)}
                >
                  <option value="">Pilih dataset</option>
                  {datasets.data?.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name} · v{d.version}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          {notice && (
            <p className="v2-notice" role="status">
              {notice}
            </p>
          )}
          {[spaces.error, projects.error, datasets.error, summary.error]
            .filter(Boolean)
            .map((error, i) => (
              <p key={i} role="alert" className="v2-error">
                {error}
              </p>
            ))}
          {(spaces.loading || projects.loading || datasets.loading) && (
            <p role="status">Memuat konteks data...</p>
          )}
          {section.startsWith("admin") &&
          identity.application_role !== "ADMIN" ? (
            <p role="alert" className="v2-error">
              403 — akses Admin diperlukan.
            </p>
          ) : (
            <>
              {selected && !section.startsWith("admin") && (
                <p
                  className={
                    selected.is_synthetic
                      ? "v2-provenance synthetic"
                      : "v2-provenance"
                  }
                >
                  {selected.is_synthetic
                    ? "DATA SINTETIS — penelitian hipotetis, bukan kejadian aktual"
                    : "DATA UNGGAHAN — hak pemrosesan menjadi tanggung jawab pemilik"}{" "}
                  ·{" "}
                  {section === "dashboards" && board
                    ? `revisi dashboard dipin ${board.configuration.revision_id}`
                    : `revisi ${selected.version}`}{" "}
                  · {selected.row_count.toLocaleString("id-ID")} record ·{" "}
                  {projects.data?.find((p) => p.id === project)?.timezone}
                </p>
              )}
              {section === "overview" && (
                <div className="v2-overview">
                  <section className="v2-overview-hero">
                    <div><span className="v2-overview-kicker">WORKSPACE INTELLIGENCE</span>
                      <h2>Semua yang penting, dalam satu tempat.</h2>
                      <p>Mulai dari data Anda, temukan pola, dan ubah hasil analisis menjadi keputusan.</p>
                      <div className="v2-overview-actions">
                        <button onClick={() => goTo("projects")}><Plus size={16} /> Buat proyek</button>
                        <button onClick={() => goTo("datasets")}>Impor dataset</button>
                        <button onClick={() => goTo("listening")}>Mulai monitoring</button>
                      </div>
                    </div>
                    <Radar className="v2-overview-radar" size={148} strokeWidth={0.8} aria-hidden="true" />
                  </section>
                  <div className="v2-overview-stats" aria-label="Ringkasan proyek">
                    <article><span>Proyek di workspace</span><strong>{projects.loading ? "?" : projects.data?.length ?? "?"}</strong><small>Proyek yang dapat diakses</small></article>
                    <article><span>Dataset proyek</span><strong>{datasets.loading ? "?" : datasets.data?.length ?? "?"}</strong><small>Dataset pada proyek terpilih</small></article>
                    <article><span>Record dataset</span><strong>{selected ? selected.row_count.toLocaleString("id-ID") : "?"}</strong><small>Revisi dataset terpilih, bukan jumlah mention</small></article>
                    <article><span>Dashboard</span><strong>{boards.loading ? "?" : boards.data?.length ?? "?"}</strong><small>Dashboard pada proyek terpilih</small></article>
                  </div>
                  <div className="v2-overview-grid">
                    <section className="v2-card v2-overview-panel"><div className="v2-panel-heading"><div><h2>Langkah berikutnya</h2><p>Bangun alur analisis sesuai kebutuhan Anda.</p></div></div>
                      <div className="v2-quick-links">
                        {[["sources", "Tambah data source", "Hubungkan sumber data"], ["prepare", "Siapkan data", "Bersihkan dan transformasikan"], ["dashboards", "Buat dashboard", "Susun visualisasi Anda"], ["assistant", "Analisis dengan AI", "Gunakan provider yang tersedia"]].map(([target, label, detail]) => (
                          <button key={target} onClick={() => goTo(target)}><span><strong>{label}</strong><small>{detail}</small></span><ArrowUpRight size={17} aria-hidden="true" /></button>
                        ))}
                      </div>
                    </section>
                    <section className="v2-card v2-overview-panel"><div className="v2-panel-heading"><div><h2>Aktivitas proyek</h2><p>Dashboard dan eksperimen yang tersimpan.</p></div></div>
                      {boards.error && <p role="alert">Dashboard: {boards.error}</p>}
                      {runs.error && <p role="alert">Eksperimen: {runs.error}</p>}
                      {boards.loading || runs.loading ? <p role="status">Memuat aktivitas...</p> : <>
                        <h3>Dashboard tersimpan</h3>
                        {boards.data?.length ? boards.data.slice(0, 3).map((item) => <button className="v2-activity-link" key={item.id} onClick={() => goTo("dashboards", { dashboard: item.id })}>{item.title}<span>Versi {item.version}</span></button>) : <p>Belum ada dashboard pada proyek ini.</p>}
                        <h3>Eksperimen model</h3>
                        {runs.data?.length ? runs.data.slice(0, 3).map((run) => <button className="v2-activity-link" key={run.id} onClick={() => goTo("ml")}>{run.kind}<span>{run.status}</span></button>) : <p>Belum ada eksperimen pada proyek ini.</p>}
                      </>}
                    </section>
                  </div>
                  {selected && <div className="v2-section-intro"><h2>Analisis dataset terpilih</h2><p>Ringkasan di bawah mengikuti revisi dan filter dataset yang aktif.</p></div>}
                </div>
              )}
              {["overview", "analytics"].includes(section) && (
                <>
                  {summary.loading ? (
                    <p role="status">Menghitung agregat database...</p>
                  ) : summary.data ? (
                    <Suspense fallback={<p>Memuat grafik...</p>}>
                      <label className="v2-inline">
                        Sentimen
                        <select
                          value={sentiment}
                          onChange={(e) => T(e.target.value)}
                        >
                          <option value="">Semua</option>
                          <option value="positive">Positif</option>
                          <option value="negative">Negatif</option>
                          <option value="neutral">Netral</option>
                          <option value="unknown">Belum terklasifikasi</option>
                        </select>
                      </label>
                      <Charts summary={summary.data} />
                      <p className="v2-help">
                        Label berasal dari record dataset, bukan otomatis
                        dianggap hasil model. NSS memakai denominator positif +
                        negatif + netral. Revisi: {summary.data.revision_id}.
                      </p>
                    </Suspense>
                  ) : (
                    <section className="v2-card">
                      <h2>Mulai dari dataset Anda</h2>
                      <p>
                        Buat workspace dan proyek, lalu impor CSV/JSON di
                        Datasets. Dataset sintetis penelitian tersedia melalui
                        seed command.
                      </p>
                      <button
                        className="primary-button"
                        onClick={() => navigate("/app/v2/projects")}
                      >
                        Kelola proyek
                      </button>
                    </section>
                  )}
                </>
              )}
              {section === "projects" && (
                <>
                <section className="v2-card v2-project-explorer">
                  <div className="v2-explorer-heading"><div><h2>Proyek workspace</h2><p>Pilih proyek untuk melanjutkan analisis atau buat proyek baru di bawah.</p></div><span>{projects.loading ? "Memuat proyek..." : projects.error ? "Jumlah tidak tersedia" : `${projects.data?.length ?? 0} proyek`}</span></div>
                  <label>Cari proyek<input type="search" value={projectFind} onChange={(event) => ProjectFind(event.target.value)} placeholder="Nama proyek" /></label>
                  <div className="v2-project-list">
                    {projects.data?.filter((item) => item.name.toLocaleLowerCase().includes(projectFind.toLocaleLowerCase())).map((item) => <article key={item.id}>
                      <Layers size={20} aria-hidden="true"/><h3>{item.name}</h3><p>Zona waktu: {item.timezone}</p>
                      <button className="secondary-button" onClick={() => { P(item.id); goTo("datasets", { project: item.id }); }}>Buka dataset</button>
                    </article>)}
                    {!projects.loading && !projects.error && !projects.data?.length && <p>Belum ada proyek. Buat proyek pertama di bawah.</p>}
                    {!!projects.data?.length && !projects.data.some((item) => item.name.toLocaleLowerCase().includes(projectFind.toLocaleLowerCase())) && <p>Proyek tidak ditemukan.</p>}
                  </div>
                </section>
                <div className="v2-grid">
                  <section className="v2-card">
                    <h2>Buat workspace</h2>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        void action(async () => {
                          const w = await api<Workspace>("/v1/workspaces", {
                            method: "POST",
                            body: JSON.stringify({ name: workspaceName }),
                          });
                          W(w.id);
                          WN("");
                        });
                      }}
                    >
                      <label>
                        Nama workspace
                        <input
                          value={workspaceName}
                          onChange={(e) => WN(e.target.value)}
                          required
                          maxLength={100}
                        />
                      </label>
                      <button className="primary-button" disabled={busy}>
                        Buat workspace
                      </button>
                    </form>
                  </section>
                  <section className="v2-card">
                    <h2>Buat proyek</h2>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        void action(async () => {
                          const p = await api<Project>("/v1/projects", {
                            method: "POST",
                            body: JSON.stringify({
                              workspace_id: workspace,
                              name: projectName,
                              timezone: "Asia/Jakarta",
                            }),
                          });
                          P(p.id);
                          PN("");
                        });
                      }}
                    >
                      <label>
                        Nama proyek
                        <input
                          value={projectName}
                          onChange={(e) => PN(e.target.value)}
                          required
                          maxLength={100}
                        />
                      </label>
                      <button
                        className="primary-button"
                        disabled={busy || !workspace}
                      >
                        Buat proyek
                      </button>
                    </form>
                    <p>
                      Pengaturan timezone, brand, aturan, membership, dan
                      laporan tersedia pada modul existing.
                    </p>
                    <a href={`/app/projects?workspace=${workspace}`}>
                      Buka pengaturan proyek & brand
                    </a>
                  </section>
                </div>
                </>
              )}
              {section === "datasets" && (
                <>
                  <section className="v2-card v2-dataset-explorer">
                    <div className="v2-explorer-heading"><div><h2>Dataset workspace</h2><p>Pilih dataset untuk melihat revisi, skema, dan record.</p></div><span>{datasets.loading ? "Memuat dataset..." : datasets.error ? "Jumlah tidak tersedia" : `${datasets.data?.length ?? 0} dataset`}</span></div>
                    <label>Cari dataset<input type="search" placeholder="Nama dataset" value={datasetFind} onChange={(event) => DatasetFind(event.target.value)} /></label>
                    <div className="v2-dataset-list">
                      {datasets.data?.filter((item) => item.name.toLocaleLowerCase().includes(datasetFind.toLocaleLowerCase())).map((item) => (
                        <button key={item.id} className={item.id === dataset ? "selected" : ""} aria-pressed={item.id === dataset} onClick={() => D(item.id)}>
                          <Database size={19} aria-hidden="true"/><span><strong>{item.name}</strong><small>v{item.version} ? {item.row_count.toLocaleString("id-ID")} record ? {item.is_synthetic ? "Data sintetis" : "Data pengguna"}</small></span>
                        </button>
                      ))}
                      {!datasets.loading && !datasets.error && !datasets.data?.length && <p>Belum ada dataset di proyek ini. Impor file untuk memulai.</p>}
                      {!!datasets.data?.length && !datasets.data.some((item) => item.name.toLocaleLowerCase().includes(datasetFind.toLocaleLowerCase())) && <p>Dataset tidak ditemukan.</p>}
                    </div>
                  </section>
                  <section className="v2-card">
                    <h2>Impor dataset CSV atau JSON</h2>
                    <p>
                      Maksimum 2 MB dan 50.000 record. Kolom published_at wajib
                      memakai timestamp dengan offset. File tidak menjalankan
                      formula atau kode.
                    </p>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (!upload) return;
                        void action(async () => {
                          const f = new FormData();
                          f.append("file", upload);
                          const imported = await api<{ dataset_id: string }>(
                            `/v1/projects/${project}/datasets/import`,
                            {
                              method: "POST",
                              body: f,
                            },
                          );
                          D(imported.dataset_id);
                          U(null);
                        });
                      }}
                    >
                      <input
                        aria-label="File dataset"
                        type="file"
                        accept=".csv,.json,.xlsx"
                        onChange={(e) => U(e.target.files?.[0] ?? null)}
                      />
                      <label className="v2-checkbox">
                        <input
                          type="checkbox"
                          checked={rights}
                          onChange={(e) => R(e.target.checked)}
                        />{" "}
                        Saya memiliki hak untuk memproses data ini.
                      </label>
                      <button
                        className="primary-button"
                        disabled={busy || !project || !upload || !rights}
                      >
                        Impor dataset
                      </button>
                    </form>
                  </section>
                  {rows.error && <p role="alert">{rows.error}</p>}
                  {selected && (
                    <section className="v2-card">
                      <h2>Preview dataset</h2>
                      <input
                        aria-label="Cari record"
                        placeholder="Cari record..."
                        value={search}
                        onChange={(e) => S(e.target.value)}
                      />
                      <div className="v2-selectors">
                        <label>
                          Urutkan record
                          <select
                            value={recordSort}
                            onChange={(event) => {
                              RecordSort(event.target.value);
                              Page(1);
                            }}
                          >
                            <option value="">Urutan sumber</option>
                            {selected.columns.map((column) => (
                              <option key={column}>{column}</option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Tipe pengurutan
                          <select
                            value={recordSortType}
                            onChange={(event) => {
                              RecordSortType(event.target.value);
                              Page(1);
                            }}
                          >
                            <option value="text">Teks</option>
                            <option value="numeric">Numerik</option>
                            <option value="datetime">Tanggal/waktu</option>
                          </select>
                        </label>
                        <label>
                          <input
                            type="checkbox"
                            checked={recordDescending}
                            onChange={(event) => {
                              RecordDescending(event.target.checked);
                              Page(1);
                            }}
                          />
                          Urutan menurun
                        </label>
                        <label>
                          Kolom filter record
                          <select
                            value={recordField}
                            onChange={(event) =>
                              RecordField(event.target.value)
                            }
                          >
                            <option value="">Tanpa filter</option>
                            {selected.columns.map((column) => (
                              <option key={column}>{column}</option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Nilai filter record
                          <input
                            maxLength={200}
                            value={recordValue}
                            onChange={(event) =>
                              RecordValue(event.target.value)
                            }
                          />
                        </label>
                        <button
                          type="button"
                          onClick={() => {
                            RecordFilter(
                              recordField
                                ? { field: recordField, value: recordValue }
                                : null,
                            );
                            Page(1);
                          }}
                        >
                          Terapkan filter record
                        </button>
                      </div>
                      {rows.loading && <p role="status">Memuat record...</p>}
                      {rows.data && (
                        <>
                          <div className="v2-table v2-data-preview">
                            <table>
                              <thead>
                                <tr>
                                  <th>Baris</th>
                                  {rows.data.columns.map((c) => (
                                    <th key={c}>{c}</th>
                                  ))}
                                </tr>
                              </thead>
                              <tbody>
                                {rows.data.items.map((row) => (
                                  <tr key={row.row_number}>
                                    <td>{row.row_number}</td>
                                    {rows.data!.columns.map((c) => (
                                      <td key={c}>
                                        {String(typeof row.data[c] === "object" ? JSON.stringify(row.data[c]) : row.data[c] ?? "N/A").length > 100 ? (
                                          <details><summary className="v2-preview-cell">{typeof row.data[c] === "object" ? JSON.stringify(row.data[c]) : String(row.data[c] ?? "N/A")}</summary><div>{typeof row.data[c] === "object" ? JSON.stringify(row.data[c]) : String(row.data[c] ?? "N/A")}</div></details>
                                        ) : <div>{typeof row.data[c] === "object" ? JSON.stringify(row.data[c]) : String(row.data[c] ?? "N/A")}</div>}
                                      </td>
                                    ))}
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                          <div className="v2-actions">
                            <span>
                              {rows.data.total} record · halaman {page}
                            </span>
                            <button
                              className="secondary-button"
                              disabled={page === 1}
                              onClick={() => Page(page - 1)}
                            >
                              Sebelumnya
                            </button>
                            <button
                              className="secondary-button"
                              disabled={page * 20 >= rows.data.total}
                              onClick={() => Page(page + 1)}
                            >
                              Berikutnya
                            </button>
                          </div>
                        </>
                      )}
                    </section>
                  )}
                </>
              )}
              {section === "prepare" && selected && (
                <div className="v2-grid">
                  <section className="v2-card">
                    <h2>Transformasi berversi</h2>
                    <p>
                      Raw dataset dipertahankan; hasil selalu menjadi revisi
                      baru.
                    </p>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        void action(() =>
                          api(base + "/transform", {
                            method: "POST",
                            body: JSON.stringify({
                              revision_id: selected.revision_id,
                              operation,
                              column: column || null,
                              value: rename || null,
                            }),
                          }),
                        );
                      }}
                    >
                      <label>
                        Operasi
                        <select
                          value={operation}
                          onChange={(e) => O(e.target.value)}
                        >
                          <option value="remove_duplicates">
                            Hapus duplikat persis
                          </option>
                          <option value="drop_missing">
                            Hapus baris dengan nilai kosong
                          </option>
                          <option value="rename_column">
                            Ganti nama kolom
                          </option>
                        </select>
                      </label>
                      <label>
                        Kolom
                        <select
                          value={column}
                          onChange={(e) => C(e.target.value)}
                        >
                          <option value="">Pilih kolom</option>
                          {selected.columns.map((c) => (
                            <option key={c}>{c}</option>
                          ))}
                        </select>
                      </label>
                      {operation === "rename_column" && (
                        <label>
                          Nama baru
                          <input
                            value={rename}
                            onChange={(e) => Rename(e.target.value)}
                            required
                          />
                        </label>
                      )}
                      <button className="primary-button" disabled={busy}>
                        Buat revisi baru
                      </button>
                    </form>
                  </section>
                  <section className="v2-card">
                    <h2>Statistik deskriptif</h2>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        void action(async () =>
                          ST(
                            await api(
                              base +
                                "/statistics?column=" +
                                encodeURIComponent(statsColumn),
                            ),
                          ),
                        );
                      }}
                    >
                      <label>
                        Kolom
                        <select
                          aria-label="Kolom statistik"
                          value={statsColumn}
                          onChange={(e) => SC(e.target.value)}
                        >
                          <option value="">Pilih kolom</option>
                          {selected.columns.map((c) => (
                            <option key={c}>{c}</option>
                          ))}
                        </select>
                      </label>
                      <button
                        className="primary-button"
                        disabled={busy || !statsColumn}
                      >
                        Hitung statistik
                      </button>
                    </form>
                    {stats && (
                      <dl className="v2-stats">
                        {Object.entries(stats).map(([k, v]) => (
                          <div key={k}>
                            <dt>{k}</dt>
                            <dd>{v === null ? "N/A" : String(v)}</dd>
                          </div>
                        ))}
                      </dl>
                    )}
                  </section>
                </div>
              )}
              {selected && ["datasets", "prepare", "eda", "sentiment", "ml", "visualizations", "dashboards", "insight"].includes(section) && (
                <section className="v2-workflow-bar" aria-label="Lanjutkan alur analisis">
                  <div><strong>Lanjutkan analisis</strong><span>Konteks proyek dan dataset tetap dipilih.</span></div>
                  <div className="v2-workflow-actions">
                    {(section === "datasets" ? [["prepare", "Bersihkan data"], ["eda", "Analisis data"]] :
                      section === "prepare" ? [["eda", "Jelajahi data"], ["visualizations", "Buat visualisasi"]] :
                      section === "eda" ? [["visualizations", "Visualisasi"], ["dashboards", "Dashboard"], ["assistant", "Tanya AI"]] :
                      section === "sentiment" ? [["datasets", "Lihat record"], ["dashboards", "Dashboard"]] :
                      section === "ml" ? [["visualizations", "Visualisasi"], ["dashboards", "Dashboard"]] :
                      section === "visualizations" ? [["dashboards", "Dashboard"], ["assistant", "Tanya AI"]] :
                      section === "dashboards" ? [["assistant", "Tanya AI"], ["reports", "Laporan"]] : [["datasets", "Lihat dataset"]]).map(([target, label]) => (
                      <button className="secondary-button" key={target} onClick={() => goTo(target)}>{label}</button>
                    ))}
                  </div>
                </section>
              )}
              {selected && (
                <Suspense fallback={<p>Memuat studio...</p>}>
                  {section === "prepare" && (
                    <PreparationStudio
                      base={base}
                      revision={selected.revision_id}
                      columns={selected.columns}
                      onSaved={() => N((n) => n + 1)}
                    />
                  )}
                  {section === "eda" && (
                    <EdaStudio
                      base={base}
                      revision={selected.revision_id}
                      columns={selected.columns}
                    />
                  )}
                  {section === "geography" && (
                    <DatasetGeography
                      base={base}
                      revision={selected.revision_id}
                    />
                  )}
                  {section === "visualizations" && (
                    <VisualizationStudio
                      base={base}
                      revision={selected.revision_id}
                      columns={selected.columns}
                    />
                  )}
                  {section === "datasets" && (
                    <DatasetTools
                      base={base}
                      name={selected.name}
                      revision={selected.revision_id}
                      onSaved={() => N((n) => n + 1)}
                    />
                  )}
                </Suspense>
              )}
              {(section === "sources" || section === "listening" || section === "admin-connectors") && (
                <Suspense fallback={<p>Memuat sumber...</p>}>
                  <SourceStudio
                    project={project}
                    admin={identity.application_role === "ADMIN"}
                    global={section === "admin-connectors"}
                    onOpenDataset={(id) => { D(id); N((value) => value + 1); goTo("sentiment", { dataset: id }); }}
                    onChanged={() => N((n) => n + 1)}
                  />
                </Suspense>
              )}
              {section === "profile" && (
                <Suspense fallback={<p>Memuat sesi...</p>}>
                  <AccountSessions />
                </Suspense>
              )}
              {section === "assistant" && (
                <Suspense fallback={<p>Memuat analyst...</p>}>
                  <AnalystAssistant
                    onRevisionChanged={() => N((value) => value + 1)}
                    project={project}
                    dataset={dataset}
                    revision={selected?.revision_id ?? ""}
                  />
                </Suspense>
              )}
              {["pipelines", "reports", "alerts"].includes(section) && (
                <Suspense fallback={<p>Memuat workflow...</p>}>
                  <WorkflowStudio
                    project={project}
                    dataset={dataset}
                    revision={selected?.revision_id ?? ""}
                    kind={
                      section === "pipelines"
                        ? "pipeline"
                        : section === "reports"
                          ? "report"
                          : "alert"
                    }
                  />
                </Suspense>
              )}
              {["admin-system", "admin-usage"].includes(section) &&
                identity.application_role === "ADMIN" && (
                  <Suspense fallback={<p>Memuat monitoring...</p>}>
                    <SystemMonitoring usage={section === "admin-usage"} />
                  </Suspense>
                )}
              {section === "projects" && (
                <Suspense fallback={<p>Memuat pengaturan...</p>}>
                  <ProjectSettingsEditor
                    project={project}
                    workspace={workspace}
                    role={
                      spaces.data?.find((w) => w.id === workspace)?.role ??
                      "viewer"
                    }
                    onChanged={() => N((n) => n + 1)}
                  />
                </Suspense>
              )}
              {section === "scenarios" && (
                <Suspense fallback={<p>Memuat skenario...</p>}>
                  <ScenarioStudio
                    project={project}
                    dataset={dataset}
                    revision={selected?.revision_id ?? ""}
                  />
                </Suspense>
              )}
              {section === "sentiment" && selected && (
                <Suspense fallback={<p>Memuat sentimen...</p>}>
                  <SocialAnalytics key={`social/${base}/${selected.revision_id}`} base={base} revision={selected.revision_id} columns={selected.columns} onSentiment={(label) => SocialDrill((old) => ({label, sequence: old.sequence + 1}))} />
                  <SentimentStudio
                    key={`sentiment/${base}/${selected.revision_id}`}
                    base={base}
                    revision={selected.revision_id}
                    columns={selected.columns}
                    drill={socialDrill}
                    writable={["owner", "analyst"].includes(sentimentAccess.data?.effective_role ?? "")}
                    onChanged={() => N((n) => n + 1)}
                  />
                </Suspense>
              )}
              {section === "ml" && (
                <>
                  <section className="v2-card">
                    <h2>Training job</h2>
                    <p>
                      Evaluasi dan artifact JSON dihitung oleh worker; tidak ada
                      progress atau metrik simulasi. Forecast memerlukan
                      sedikitnya 14 hari data. Fitur numerik dipisahkan dari
                      target.
                    </p>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (!selected) return;
                        void action(
                          () =>
                            api(`/v1/projects/${project}/ml-runs`, {
                              method: "POST",
                              body: JSON.stringify({
                                dataset_id: dataset,
                                revision_id: selected.revision_id,
                                kind,
                                target: target || null,
                                features: features
                                  .split(",")
                                  .map((x) => x.trim())
                                  .filter(Boolean),
                                horizon,
                                date_column: forecastDate,
                                forecast_metric:
                                  kind === "forecast"
                                    ? forecastMetric || null
                                    : null,
                                forecast_filter:
                                  kind === "forecast" && forecastField
                                    ? { [forecastField]: forecastValue }
                                    : {},
                                algorithm: algorithm || null,
                                hyperparameters: JSON.parse(parameters),
                                validation,
                                tune,
                                test_fraction: testFraction,
                                folds,
                                seed: randomSeed,
                              }),
                            }),
                          "Job dimasukkan ke antrean. Jalankan worker untuk memproses.",
                        );
                      }}
                    >
                      <label>
                        Task
                        <select
                          value={kind}
                          onChange={(e) => {
                            K(e.target.value);
                            Algorithm("");
                          }}
                        >
                          <option value="forecast">
                            Forecast volume — Exponential Smoothing
                          </option>
                          <option value="classification">
                            Classification — Logistic Regression
                          </option>
                          <option value="regression">Regression — Ridge</option>
                          <option value="clustering">
                            Clustering — K-Means
                          </option>
                        </select>
                      </label>
                      <label>
                        Algoritma
                        <select
                          aria-label="Algoritma ML"
                          value={algorithm}
                          onChange={(e) => Algorithm(e.target.value)}
                        >
                          <option value="">Default teruji</option>
                          {(
                            {
                              classification: [
                                "logistic_regression",
                                "decision_tree",
                                "random_forest",
                                "svm",
                                "knn",
                                "gradient_boosting",
                              ],
                              regression: [
                                "linear_regression",
                                "ridge",
                                "lasso",
                                "random_forest_regressor",
                                "gradient_boosting_regressor",
                              ],
                              clustering: ["kmeans", "dbscan", "hierarchical"],
                              forecast: [
                                "moving_average",
                                "exponential_smoothing",
                                "arima",
                                "sarima",
                              ],
                            } as Record<string, string[]>
                          )[kind].map((a) => (
                            <option key={a}>{a}</option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Hyperparameters (JSON)
                        <textarea
                          value={parameters}
                          onChange={(e) => Parameters(e.target.value)}
                        />
                      </label>
                      <label>
                        Random seed
                        <input type="number" min={0} max={2147483647} step={1} required value={randomSeed} onChange={(event) => RandomSeed(Number(event.target.value))} />
                      </label>
                      {["classification", "regression"].includes(kind) && <div className="v2-selectors">
                        <label>Proporsi holdout pengujian<input type="number" min={0.1} max={0.4} step={0.05} required value={testFraction} onChange={(event) => TestFraction(Number(event.target.value))} /></label>
                        <label>Jumlah fold validasi / tuning<input type="number" min={2} max={5} step={1} required value={folds} onChange={(event) => Folds(Number(event.target.value))} /></label>
                      </div>}
                      {!["forecast", "clustering"].includes(kind) && (
                        <>
                          <label>
                            Strategi validasi
                            <select
                              value={validation}
                              onChange={(e) => Validation(e.target.value)}
                            >
                              <option value="holdout">Holdout</option>
                              <option value="cross_validation">
                                Cross-validation pada training split
                              </option>
                              <option value="chronological">
                                Chronological (published_at)
                              </option>
                            </select>
                          </label>
                          <label className="v2-checkbox">
                            <input
                              type="checkbox"
                              checked={tune}
                              onChange={(e) => Tune(e.target.checked)}
                            />
                            Tuning pada training split (algoritma yang
                            mendukung)
                          </label>
                        </>
                      )}
                      {kind === "forecast" ? (
                        <>
                          <label>
                            Horizon hari
                            <input
                              type="number"
                              min={1}
                              max={30}
                              value={horizon}
                              onChange={(e) => H(Number(e.target.value))}
                            />
                          </label>
                          <label>
                            Kolom tanggal forecast
                            <select
                              value={forecastDate}
                              onChange={(event) =>
                                ForecastDate(event.target.value)
                              }
                            >
                              {selected?.columns.map((column) => (
                                <option key={column}>{column}</option>
                              ))}
                            </select>
                          </label>
                          <label>
                            Metric forecast
                            <select
                              value={forecastMetric}
                              onChange={(event) =>
                                ForecastMetric(event.target.value)
                              }
                            >
                              <option value="">Jumlah record per hari</option>
                              {selected?.columns.map((column) => (
                                <option key={column}>{column}</option>
                              ))}
                            </select>
                          </label>
                          <label>
                            Kolom filter forecast
                            <select
                              value={forecastField}
                              onChange={(event) =>
                                ForecastField(event.target.value)
                              }
                            >
                              <option value="">Tanpa filter</option>
                              {selected?.columns.map((column) => (
                                <option key={column}>{column}</option>
                              ))}
                            </select>
                          </label>
                          {forecastField && (
                            <label>
                              Nilai filter forecast
                              <input
                                value={forecastValue}
                                onChange={(event) =>
                                  ForecastValue(event.target.value)
                                }
                              />
                            </label>
                          )}
                        </>
                      ) : (
                        <>
                          <label>
                            Fitur numerik, pisahkan koma
                            <input
                              value={features}
                              onChange={(e) => Features(e.target.value)}
                              placeholder="engagement"
                              required
                            />
                          </label>
                          {kind !== "clustering" && (
                            <label>
                              Target
                              <select
                                value={target}
                                onChange={(e) => Target(e.target.value)}
                              >
                                <option value="">Pilih target</option>
                                {selected?.columns.map((c) => (
                                  <option key={c}>{c}</option>
                                ))}
                              </select>
                            </label>
                          )}
                        </>
                      )}
                      <button
                        className="primary-button"
                        disabled={busy || !selected}
                      >
                        Jalankan training
                      </button>
                    </form>
                  </section>
                  {runs.error && <p role="alert">{runs.error}</p>}
                  {runs.data?.map((run) => (
                    <section className="v2-card" key={run.id}>
                      <h3>
                        {run.kind} · {run.status}
                      </h3>
                      {run.error_code && <p role="alert">{run.error_code}</p>}
                      {["queued", "running"].includes(run.status) && (
                        <button
                          className="secondary-button"
                          disabled={busy}
                          onClick={() =>
                            void action(() =>
                              api(
                                `/v1/projects/${project}/ml-runs/${run.id}/cancel`,
                                { method: "POST" },
                              ),
                            )
                          }
                        >
                          Batalkan training
                        </button>
                      )}
                      {run.result && (
                        <>
                          <div className="v2-actions">
                            <a
                              href={`/v1/projects/${project}/ml-runs/${run.id}/artifact`}
                            >
                              Unduh artifact model
                            </a>
                            {run.kind === "forecast" && (
                              <a
                                href={`/v1/projects/${project}/ml-runs/${run.id}/export`}
                              >
                                Unduh forecast CSV
                              </a>
                            )}
                          </div>
                          <p>
                            {run.result.algorithm} ·{" "}
                            {run.result.is_synthetic
                              ? "DATA SINTETIS"
                              : "Dataset pengguna"}
                          </p>
                          <dl className="v2-stats">
                            {Object.entries(run.result.metrics).map(
                              ([k, v]) => (
                                <div key={k}>
                                  <dt>{k}</dt>
                                  <dd>
                                    {typeof v === "number"
                                      ? v.toFixed(4)
                                      : v === null
                                        ? "Tidak tersedia"
                                        : JSON.stringify(v)}
                                  </dd>
                                </div>
                              ),
                            )}
                          </dl>
                          {run.result.predictions && (
                            <Suspense fallback={<p>Memuat prediksi...</p>}>
                              <SingleChart
                                title="Forecast volume (bukan hasil pemilihan)"
                                option={{
                                  xAxis: {
                                    type: "category",
                                    data: [
                                      ...(run.result.history ?? []),
                                      ...run.result.predictions,
                                    ].map((x) => x.date),
                                  },
                                  yAxis: { type: "value" },
                                  series: [
                                    {
                                      name: "Historis",
                                      type: "line",
                                      data: run.result.history?.map(
                                        (x) => x.value,
                                      ),
                                    },
                                    {
                                      name: "Prediksi",
                                      type: "line",
                                      lineStyle: { type: "dashed" },
                                      data: [
                                        ...(run.result.history ?? []).map(
                                          () => null,
                                        ),
                                        ...run.result.predictions.map(
                                          (x) => x.value,
                                        ),
                                      ],
                                    },
                                    ...["lower", "upper"]
                                      .filter((key) =>
                                        run.result!.predictions!.some(
                                          (p) =>
                                            p[key as "lower" | "upper"] !==
                                            undefined,
                                        ),
                                      )
                                      .map((key) => ({
                                        name:
                                          key === "lower"
                                            ? "Batas bawah 95%"
                                            : "Batas atas 95%",
                                        type: "line",
                                        lineStyle: { type: "dotted" },
                                        data: [
                                          ...(run.result!.history ?? []).map(
                                            () => null,
                                          ),
                                          ...run.result!.predictions!.map(
                                            (p) =>
                                              p[key as "lower" | "upper"] ??
                                              null,
                                          ),
                                        ],
                                      })),
                                  ],
                                }}
                              />
                            </Suspense>
                          )}
                          <ul>
                            {run.result.limitations?.map((x) => (
                              <li key={x}>{x}</li>
                            ))}
                          </ul>
                          {run.kind !== "forecast" && (
                            <details>
                              <summary>Prediksi data baru</summary>
                              <p>
                                Masukkan array JSON record dengan fitur numerik
                                yang sama seperti training. Input tidak menjadi
                                dataset otomatis.
                              </p>
                              <textarea
                                aria-label={`Input prediksi ${run.id}`}
                                value={predictionInput}
                                onChange={(e) => PI(e.target.value)}
                                placeholder="Array JSON record fitur"
                              />
                              <button
                                className="primary-button"
                                disabled={busy || !predictionInput}
                                onClick={() =>
                                  void action(async () => {
                                    let records: unknown;
                                    try {
                                      records = JSON.parse(predictionInput);
                                    } catch {
                                      throw new ApiError(
                                        422,
                                        "Input JSON tidak valid.",
                                      );
                                    }
                                    const result = await api<{
                                      predictions: unknown[];
                                    }>(
                                      `/v1/projects/${project}/ml-runs/${run.id}/predict`,
                                      {
                                        method: "POST",
                                        body: JSON.stringify({ records }),
                                      },
                                    );
                                    Prediction({
                                      id: run.id,
                                      values: result.predictions,
                                    });
                                  }, "Prediksi dihitung dari artifact model.")
                                }
                              >
                                Hitung prediksi
                              </button>
                              {prediction?.id === run.id && (
                                <>
                                  <button onClick={downloadInference}>
                                    Unduh hasil inference JSON
                                  </button>
                                  <pre className="v2-insight">
                                    {JSON.stringify(prediction.values, null, 2)}
                                  </pre>
                                </>
                              )}
                            </details>
                          )}
                        </>
                      )}
                    </section>
                  ))}
                  <ModelComparison
                    key={project}
                    project={project}
                    runs={runs.data ?? []}
                  />
                  {selected && (
                    <MlSchedules
                      key={`ml-schedules-${project}`}
                      project={project}
                      onQueued={() => MlNonce((value) => value + 1)}
                      buildConfig={() => ({
                        dataset_id: dataset,
                        revision_id: selected.revision_id,
                        kind,
                        target: target || null,
                        features: features
                          .split(",")
                          .map((value) => value.trim())
                          .filter(Boolean),
                        horizon,
                        date_column: forecastDate,
                        forecast_metric:
                          kind === "forecast" ? forecastMetric || null : null,
                        forecast_filter:
                          kind === "forecast" && forecastField
                            ? { [forecastField]: forecastValue }
                            : {},
                        algorithm: algorithm || null,
                        hyperparameters: JSON.parse(parameters),
                        validation,
                        tune,
                        test_fraction: testFraction,
                        folds,
                        seed: randomSeed,
                      })}
                    />
                  )}
                </>
              )}
              {section === "dashboards" && (
                <section className="v2-card">
                  <h2>Konfigurasi dashboard tersimpan</h2>
                  <label>
                    Dashboard
                    <select
                      aria-label="Dashboard tersimpan V2"
                      value={board?.id ?? ""}
                      onChange={(e) => {
                        const b = boards.data?.find(
                          (x) => x.id === e.target.value,
                        );
                        Board(b ?? null);
                        if (b) {
                          DT(b.title);
                          D(b.configuration.dataset_id);
                          Widgets(b.configuration.widgets);
                          Layout(b.configuration.layout ?? []);
                          ChartSpecs(b.configuration.chart_specs ?? {});
                          ForecastRunIds(
                            b.configuration.forecast_run_ids ?? [],
                          );
                          BS(b.configuration.filters?.sentiment ?? "");
                          BP(b.configuration.filters?.platform ?? "");
                          BoardDateFrom(
                            b.configuration.filters?.date_from ?? "",
                          );
                          BoardDateTo(b.configuration.filters?.date_to ?? "");
                        }
                      }}
                    >
                      <option value="">Dashboard baru</option>
                      {boards.data?.map((b) => (
                        <option key={b.id} value={b.id}>
                          {b.title}
                        </option>
                      ))}
                    </select>
                  </label>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (!selected) return;
                      void action(async () => {
                        const body = JSON.stringify({
                          title: dashboardTitle,
                          dataset_id: dataset,
                          revision_id: activeRevision,
                          widgets,
                          layout: layout.filter((l) => widgets.includes(l.id)),
                          chart_specs: Object.fromEntries(
                            Object.entries(chartSpecs).filter(([id]) =>
                              widgets.includes(id),
                            ),
                          ),
                          forecast_run_ids: widgets.includes("forecasts")
                            ? forecastRunIds
                            : [],
                          text_content: widgets.includes("text") ? dashboardText : "",
                          filters: {
                            ...(boardSentiment
                              ? { sentiment: boardSentiment }
                              : {}),
                            ...(boardPlatform
                              ? { platform: boardPlatform }
                              : {}),
                            ...(boardDateFrom
                              ? { date_from: boardDateFrom }
                              : {}),
                            ...(boardDateTo ? { date_to: boardDateTo } : {}),
                          },
                          expected_version: board?.version ?? null,
                        });
                        const saved = await api<{
                          id: string;
                          version: number;
                        }>(
                          `/v1/projects/${project}/dashboards${board ? "/" + board.id : ""}`,
                          { method: board ? "PUT" : "POST", body },
                        );
                        Board({
                          id: saved.id,
                          version: saved.version,
                          title: dashboardTitle,
                          configuration: JSON.parse(body),
                        });
                      });
                    }}
                  >
                    <label>
                      Judul
                      <input
                        aria-label="Judul dashboard"
                        value={dashboardTitle}
                        onChange={(e) => DT(e.target.value)}
                        required
                        maxLength={100}
                      />
                    </label>
                    <div className="v2-widget-options">
                      {[
                        "kpi",
                        "trend",
                        "sentiment",
                        "platform",
                        "topic",
                        "entity",
                        "table",
                        "forecasts",
                        "insight_history",
                        "text",
                        ...(selected?.columns.includes("institution_id")
                          ? ["scenario"]
                          : []),
                      ].map((w) => (
                        <label key={w}>
                          <input
                            type="checkbox"
                            checked={widgets.includes(w)}
                            onChange={(e) =>
                              Widgets(
                                e.target.checked
                                  ? [...widgets, w]
                                  : widgets.filter((x) => x !== w),
                              )
                            }
                          />
                          {w}
                        </label>
                      ))}
                    </div>
                    {widgets.includes("text") && <label>Isi catatan dashboard<textarea maxLength={5000} value={dashboardText} onChange={(event) => DashboardText(event.target.value)} placeholder="Konteks, metodologi, batas analisis atau catatan pembaca." /></label>}
                    {selected && (
                      <Suspense fallback={<p>Memuat editor grafik...</p>}>
                        <DashboardChartEditor
                          project={project}
                          datasets={datasets.data ?? []}
                          columns={selected.columns}
                          widgets={widgets}
                          specs={chartSpecs}
                          onWidgets={Widgets}
                          onSpecs={ChartSpecs}
                        />
                      </Suspense>
                    )}
                    {widgets.includes("forecasts") && (
                      <fieldset>
                        <legend>
                          Eksperimen forecast terpin (maksimal sepuluh)
                        </legend>
                        {runs.data
                          ?.filter((run) => run.kind === "forecast")
                          .map((run) => (
                            <label className="v2-checkbox" key={run.id}>
                              <input
                                type="checkbox"
                                checked={forecastRunIds.includes(run.id)}
                                disabled={
                                  !forecastRunIds.includes(run.id) &&
                                  forecastRunIds.length >= 10
                                }
                                onChange={(event) =>
                                  ForecastRunIds(
                                    event.target.checked
                                      ? [...forecastRunIds, run.id]
                                      : forecastRunIds.filter(
                                          (id) => id !== run.id,
                                        ),
                                  )
                                }
                              />
                              {run.config?.forecast_metric ?? "Volume record"} ·{" "}
                              {run.result?.algorithm ?? "Training"} ·{" "}
                              {run.status}
                            </label>
                          ))}
                      </fieldset>
                    )}
                    <button
                      className="primary-button"
                      disabled={busy || !selected || !widgets.length}
                    >
                      Simpan dashboard
                    </button>
                  </form>
                  <div className="v2-selectors">
                    <label>
                      Sentimen dashboard
                      <select
                        value={boardSentiment}
                        onChange={(e) => BS(e.target.value)}
                      >
                        <option value="">Semua</option>
                        {["positive", "negative", "neutral", "unknown"].map(
                          (s) => (
                            <option key={s}>{s}</option>
                          ),
                        )}
                      </select>
                    </label>
                    <label>
                      Platform dashboard
                      <input
                        value={boardPlatform}
                        onChange={(e) => BP(e.target.value)}
                        placeholder="Semua platform"
                      />
                    </label>
                    <label>
                      Tanggal mulai dashboard
                      <input
                        type="date"
                        value={boardDateFrom}
                        max={boardDateTo || undefined}
                        onChange={(event) => BoardDateFrom(event.target.value)}
                      />
                    </label>
                    <label>
                      Tanggal akhir dashboard
                      <input
                        type="date"
                        value={boardDateTo}
                        min={boardDateFrom || undefined}
                        onChange={(event) => BoardDateTo(event.target.value)}
                      />
                    </label>
                  </div>
                  {summary.error && <p role="alert">{summary.error}</p>}
                  {summary.data && (
                    <Suspense fallback={<p>Memuat widget...</p>}>
                      {board && (
                        <div className="v2-actions">
                          <button
                            className="secondary-button"
                            disabled={busy}
                            onClick={() =>
                              void action(() =>
                                api(
                                  `/v1/projects/${project}/dashboards/${board.id}/duplicate`,
                                  { method: "POST" },
                                ),
                              )
                            }
                          >
                            Duplikat dashboard
                          </button>
                          <a
                            className="secondary-button"
                            href={`/v1/projects/${project}/dashboards/${board.id}/export`}
                          >
                            Ekspor dashboard JSON
                          </a>
                          <a
                            className="secondary-button"
                            href={`/v1/projects/${project}/dashboards/${board.id}/export?format=pdf`}
                          >
                            Ekspor laporan dashboard PDF
                          </a>
                          <button
                            className="secondary-button"
                            onClick={() =>
                              void action(async () => {
                                await navigator.clipboard.writeText(
                                  `${window.location.origin}/app/v2/dashboards?workspace=${workspace}&project=${project}&dashboard=${board.id}`,
                                );
                              }, "Tautan disalin. Hanya anggota workspace yang diizinkan dapat membuka.")
                            }
                          >
                            Salin tautan anggota
                          </button>
                          <button
                            className="secondary-button"
                            disabled={busy}
                            onClick={() => {
                              if (
                                window.confirm(
                                  `Hapus dashboard ${board.title}?`,
                                )
                              )
                                void action(async () => {
                                  await api(
                                    `/v1/projects/${project}/dashboards/${board.id}`,
                                    { method: "DELETE" },
                                  );
                                  Board(null);
                                });
                            }}
                          >
                            Hapus dashboard
                          </button>
                        </div>
                      )}
                      <DashboardLayout
                        project={project}
                        textContent={dashboardText}
                        forecastRunIds={forecastRunIds}
                        summary={summary.data}
                        widgets={widgets}
                        layout={layout}
                        onWidgets={Widgets}
                        onLayout={Layout}
                        base={base}
                        columns={selected?.columns ?? []}
                        chartSpecs={chartSpecs}
                        filters={{
                          ...(boardSentiment
                            ? { sentiment: boardSentiment }
                            : {}),
                          ...(boardPlatform ? { platform: boardPlatform } : {}),
                          ...(boardDateFrom
                            ? { date_from: boardDateFrom }
                            : {}),
                          ...(boardDateTo ? { date_to: boardDateTo } : {}),
                        }}
                        onCrossFilter={(column, value) => {
                          if (column === "sentiment") BS(value);
                          if (column === "platform") BP(value);
                        }}
                      />
                    </Suspense>
                  )}
                </section>
              )}
              {section === "insight" && (
                <section className="v2-card">
                  <h2>Insight dari agregat dataset</h2>
                  <p>
                    Tindakan ini mengirim agregat terpilih ke provider AI yang
                    diaktifkan Admin. Isi record mentah tidak dikirim.
                  </p>
                  <label>
                    Model
                    <select
                      value={model}
                      onChange={(e) => Model(e.target.value)}
                    >
                      <option value="">Pilih model aktif</option>
                      {models.data?.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name} · {m.model_id}
                        </option>
                      ))}
                    </select>
                  </label>
                  {models.data?.length === 0 && (
                    <p>
                      NOT CONFIGURED — Admin perlu menambahkan dan mengaktifkan
                      provider AI.
                    </p>
                  )}
                  <button
                    className="primary-button"
                    disabled={busy || !selected || !model}
                    onClick={() =>
                      void action(async () => {
                        const result = await api<{ text: string }>(
                          base + "/insight",
                          {
                            method: "POST",
                            body: JSON.stringify({
                              provider_id: model,
                              revision_id: selected!.revision_id,
                            }),
                          },
                        );
                        Insight(result.text);
                      }, "Insight dihasilkan provider.")
                    }
                  >
                    Generate Insight
                  </button>
                  {insight && <pre className="v2-insight">{insight}</pre>}
                  {selected && <MlSchedules
                    key={`insight-schedules-${project}`}
                    task="insight"
                    project={project}
                    disabled={!model}
                    buildConfig={() => ({dataset_id: dataset, revision_id: selected.revision_id, provider_id: model})}
                    onQueued={() => InsightHistoryNonce((value) => value + 1)}
                  />}
                  <InsightHistory
                    key={project}
                    project={project}
                    revisionSignal={`${insight}:${nonce}:${insightHistoryNonce}`}
                  />
                </section>
              )}
              {section === "profile" && (
                <section className="v2-card">
                  <h2>{identity.display_name}</h2>
                  <p>
                    {identity.username ?? "Identitas pengembang"} ·{" "}
                    {identity.email ?? "Email belum diatur"} ·{" "}
                    {identity.application_role ?? "USER"}
                  </p>
                  {identity.auth_mode === "account" && (
                    <button
                      className="primary-button"
                      onClick={() => navigate("/account/password")}
                    >
                      Ganti password
                    </button>
                  )}
                </section>
              )}
              {section === "admin-users" && (
                <>
                  <section className="v2-card">
                    <h2>Provisioning akun</h2>
                    <p>
                      Password awal wajib diganti ketika pengguna masuk. Tidak
                      ada pendaftaran publik.
                    </p>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        void action(async () => {
                          await api("/v1/admin/users", {
                            method: "POST",
                            body: JSON.stringify(newUser),
                          });
                          NU({ ...newUser, password: "" });
                        });
                      }}
                    >
                      {(["name", "username", "email", "password"] as const).map(
                        (field) => (
                          <label key={field}>
                            {field}
                            <input
                              type={
                                field === "password"
                                  ? "password"
                                  : field === "email"
                                    ? "email"
                                    : "text"
                              }
                              value={newUser[field]}
                              minLength={field === "password" ? 14 : 1}
                              maxLength={field === "password" ? 128 : 100}
                              required
                              autoComplete={
                                field === "password" ? "new-password" : "off"
                              }
                              onChange={(e) =>
                                NU({ ...newUser, [field]: e.target.value })
                              }
                            />
                          </label>
                        ),
                      )}
                      <label>
                        Role
                        <select
                          value={newUser.application_role}
                          onChange={(e) =>
                            NU({ ...newUser, application_role: e.target.value })
                          }
                        >
                          <option>USER</option>
                          <option>ADMIN</option>
                        </select>
                      </label>
                      <button className="primary-button" disabled={busy}>
                        Buat akun
                      </button>
                    </form>
                  </section>
                  {users.error && <p role="alert">{users.error}</p>}
                  {userSummary.error && <p role="alert">{userSummary.error}</p>}
                  {userSummary.data && (
                    <dl className="v2-stats">
                      {Object.entries(userSummary.data).map(([key, count]) => (
                        <div key={key}>
                          <dt>
                            {
                              (
                                {
                                  total: "Total pengguna",
                                  active: "Akun aktif",
                                  inactive: "Akun nonaktif",
                                  admins: "Administrator",
                                } as Record<string, string>
                              )[key]
                            }
                          </dt>
                          <dd>{count}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                  <section className="v2-card v2-table">
                    <div className="v2-selectors">
                      <label>
                        Cari pengguna
                        <input
                          value={userSearch}
                          onChange={(e) => {
                            US(e.target.value);
                            UP(1);
                          }}
                        />
                      </label>
                      <label>
                        Filter role
                        <select
                          value={userRole}
                          onChange={(e) => {
                            UR(e.target.value);
                            UP(1);
                          }}
                        >
                          <option value="">Semua</option>
                          <option>ADMIN</option>
                          <option>USER</option>
                        </select>
                      </label>
                      <label>
                        Filter status
                        <select
                          value={userActive}
                          onChange={(e) => {
                            UA(e.target.value);
                            UP(1);
                          }}
                        >
                          <option value="">Semua</option>
                          <option value="true">Aktif</option>
                          <option value="false">Nonaktif</option>
                        </select>
                      </label>
                    </div>
                    <table>
                      <thead>
                        <tr>
                          <th>Username</th>
                          <th>Email</th>
                          <th>Role</th>
                          <th>Status</th>
                          <th>Proyek</th>
                          <th>Login terakhir</th>
                          <th>Aksi</th>
                        </tr>
                      </thead>
                      <tbody>
                        {users.data?.map((u) => (
                          <tr key={u.subject}>
                            <td>{u.username}</td>
                            <td>{u.email}</td>
                            <td>{u.application_role}</td>
                            <td>{u.active ? "Aktif" : "Nonaktif"}</td>
                            <td>{u.total_projects}</td>
                            <td>
                              {u.last_login
                                ? new Date(u.last_login).toLocaleString("id-ID")
                                : "Belum login"}
                            </td>
                            <td>
                              <button
                                disabled={busy}
                                onClick={() => EditUser({ ...u })}
                              >
                                Edit identitas
                              </button>
                              <button
                                disabled={busy}
                                onClick={() =>
                                  void action(() =>
                                    api(
                                      `/v1/admin/users/${u.subject}/revoke-sessions`,
                                      { method: "POST" },
                                    ),
                                  )
                                }
                              >
                                Cabut semua sesi
                              </button>
                              <button
                                disabled={busy}
                                onClick={() =>
                                  void action(() =>
                                    api("/v1/admin/users/" + u.subject, {
                                      method: "PUT",
                                      body: JSON.stringify({
                                        active: !u.active,
                                        application_role: u.application_role,
                                      }),
                                    }),
                                  )
                                }
                              >
                                {u.active ? "Nonaktifkan" : "Aktifkan"}
                              </button>
                              <button
                                disabled={busy}
                                onClick={() =>
                                  void action(() =>
                                    api("/v1/admin/users/" + u.subject, {
                                      method: "PUT",
                                      body: JSON.stringify({
                                        active: u.active,
                                        application_role:
                                          u.application_role === "ADMIN"
                                            ? "USER"
                                            : "ADMIN",
                                      }),
                                    }),
                                  )
                                }
                              >
                                Ubah role
                              </button>
                              <button
                                disabled={busy}
                                onClick={() => {
                                  ResetUser(u);
                                  ResetPassword("");
                                }}
                              >
                                Reset password
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <nav
                      className="v2-actions"
                      aria-label="Pagination pengguna"
                    >
                      <button
                        disabled={users.loading || userPage <= 1}
                        onClick={() => UP(userPage - 1)}
                      >
                        Pengguna sebelumnya
                      </button>
                      <span>
                        Halaman {userPage} · {users.data?.length ?? 0} akun
                      </span>
                      <button
                        disabled={
                          users.loading || (users.data?.length ?? 0) < 20
                        }
                        onClick={() => UP(userPage + 1)}
                      >
                        Pengguna berikutnya
                      </button>
                    </nav>
                  </section>
                </>
              )}
              {section === "admin-ai" && (
                <>
                  <section className="v2-card">
                    <h2>OpenAI-compatible provider</h2>
                    <p>
                      API key dienkripsi di backend. Uji koneksi mengirim
                      permintaan nyata ke endpoint chat/completions.
                    </p>
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        void action(async () => {
                          await api("/v1/admin/ai-providers", {
                            method: "POST",
                            body: JSON.stringify(provider),
                          });
                          Provider({ ...provider, api_key: "" });
                        });
                      }}
                    >
                      {(
                        ["name", "base_url", "model_id", "api_key"] as const
                      ).map((f) => (
                        <label key={f}>
                          {f}
                          <input
                            type={f === "api_key" ? "password" : "text"}
                            value={provider[f]}
                            required
                            autoComplete="off"
                            onChange={(e) =>
                              Provider({ ...provider, [f]: e.target.value })
                            }
                          />
                        </label>
                      ))}
                      <button className="primary-button" disabled={busy}>
                        Simpan provider
                      </button>
                    </form>
                  </section>
                  {providers.error && <p role="alert">{providers.error}</p>}
                  {providers.data?.map((p) => (
                    <section className="v2-card" key={p.id}>
                      <h3>{p.name}</h3>
                      <p>
                        {p.base_url} · {p.model_id} ·{" "}
                        {p.enabled ? "Aktif" : "Nonaktif"}
                      </p>
                      <div className="v2-actions">
                        <button
                          className="secondary-button"
                          disabled={busy}
                          onClick={() =>
                            void action(() =>
                              api("/v1/admin/ai-providers/" + p.id, {
                                method: "PUT",
                                body: JSON.stringify({ enabled: !p.enabled }),
                              }),
                            )
                          }
                        >
                          {p.enabled ? "Nonaktifkan" : "Aktifkan"}
                        </button>
                        <button
                          className="primary-button"
                          disabled={busy}
                          onClick={() =>
                            void action(async () => {
                              const result = await api<{ text: string }>(
                                "/v1/admin/ai-providers/" + p.id + "/test",
                                { method: "POST" },
                              );
                              Notice(result.text);
                            }, "Permintaan provider selesai.")
                          }
                        >
                          Test Connection
                        </button>
                      </div>
                      <ModelConfiguration
                        key={p.id + JSON.stringify(p.configuration)}
                        model={p}
                        models={providers.data ?? []}
                        onChanged={() => N((n) => n + 1)}
                      />
                    </section>
                  ))}
                </>
              )}
              {section === "admin-activity" && (
                <section className="v2-card">
                  <h2>Aktivitas akun dan konfigurasi</h2>
                  {events.error && <p role="alert">{events.error}</p>}
                  <ul>
                    {events.data?.map((e) => (
                      <li key={e.id}>
                        {new Date(e.created_at).toLocaleString("id-ID")} ·{" "}
                        {e.event}
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </>
          )}
          {editUser && (
            <Dialog
              title={`Edit identitas ${editUser.username}`}
              onClose={() => EditUser(null)}
            >
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void action(async () => {
                    await api(`/v1/admin/users/${editUser.subject}/identity`, {
                      method: "PUT",
                      body: JSON.stringify({
                        username: editUser.username,
                        email: editUser.email,
                      }),
                    });
                    EditUser(null);
                  });
                }}
              >
                <label>
                  Username pengguna
                  <input
                    value={editUser.username}
                    onChange={(e) =>
                      EditUser({ ...editUser, username: e.target.value })
                    }
                    required
                    minLength={3}
                    maxLength={50}
                  />
                </label>
                <label>
                  Email pengguna
                  <input
                    type="email"
                    value={editUser.email}
                    onChange={(e) =>
                      EditUser({ ...editUser, email: e.target.value })
                    }
                    required
                    maxLength={254}
                  />
                </label>
                <button className="primary-button" disabled={busy}>
                  Simpan identitas pengguna
                </button>
              </form>
            </Dialog>
          )}
          {resetUser && (
            <Dialog
              title={`Reset password ${resetUser.username}`}
              onClose={() => {
                ResetUser(null);
                ResetPassword("");
              }}
            >
              <p>
                Semua sesi pengguna dicabut dan password baru wajib diganti saat
                login berikutnya.
              </p>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void action(async () => {
                    await api(
                      "/v1/admin/users/" +
                        resetUser.subject +
                        "/reset-password",
                      {
                        method: "POST",
                        body: JSON.stringify({ password: resetPassword }),
                      },
                    );
                    ResetUser(null);
                    ResetPassword("");
                  });
                }}
              >
                <label htmlFor="admin-reset-password">Password awal baru</label>
                <input
                  id="admin-reset-password"
                  type="password"
                  autoComplete="new-password"
                  value={resetPassword}
                  onChange={(e) => ResetPassword(e.target.value)}
                  minLength={14}
                  maxLength={128}
                  required
                />
                <button
                  className="primary-button"
                  disabled={busy || resetPassword.length < 14}
                >
                  Reset dan cabut sesi
                </button>
              </form>
            </Dialog>
          )}
        </main>
      </div>
    </div>
  );
}
