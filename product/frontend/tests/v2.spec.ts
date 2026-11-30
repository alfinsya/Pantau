import { test, expect, type Page } from "@playwright/test";
import { chartTypes } from "../src/chart_types";
const initial = "TEST_ONLY_Initial_Password_2026!";
const updated = "TEST_ONLY_Changed_Password_2026!";


async function enter(page: Page, username: string, password = initial) {
  await page.goto("/login");
  await page.getByLabel("Username atau email").fill(username);
  await page.getByLabel("Password", { exact: true }).fill(password);
  const pending = page.waitForResponse(
    (r) =>
      r.url().includes("/v1/auth/login") && r.request().method() === "POST",
  );
  await page
    .getByRole("button", { name: "Masuk ke Pantau", exact: true })
    .click();
  expect((await pending).status()).toBe(200);
}
async function change(page: Page) {
  await expect(
    page.getByRole("heading", { name: "Ganti password" }),
  ).toBeVisible();
  await page.getByLabel("Password saat ini").fill(initial);
  await page.getByLabel("Password baru", { exact: true }).fill(updated);
  await page.getByLabel("Ulangi password baru").fill(updated);
  await page.getByRole("button", { name: "Simpan password baru" }).click();
  await expect(
    page.getByRole("heading", { name: "Masuk ke Pantau" }),
  ).toBeVisible();
}
test("Admin: login, data database, statistik, dashboard, worker forecasting", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await enter(page, "alfin-admin");
  await change(page);
  await enter(page, "alfin-admin", updated);
  await expect(
    page.getByRole("heading", { name: "Overview", exact: true }),
  ).toBeVisible();
  await expect(page.getByLabel("Dataset V2")).toHaveValue(/.+/);
  await expect(page.locator(".v2-provenance")).toContainText("DATA SINTETIS");
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "Datasets", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Preview dataset" }),
  ).toBeVisible();
  await expect(page.locator(".v2-table tbody tr")).toHaveCount(20);
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "Data Preparation", exact: true })
    .click();
  await page.getByLabel("Kolom statistik").selectOption("engagement");
  await page.getByRole("button", { name: "Hitung statistik" }).click();
  await expect(page.locator(".v2-stats")).toContainText("numeric_count");
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "Dashboard Builder", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Simpan dashboard", exact: true })
    .click();
  await expect(page.locator(".v2-notice")).toContainText("Perubahan disimpan.");
  await page
    .getByRole("button", { name: "Tambah widget grafik", exact: true })
    .click();
  const custom = page.locator("details").filter({
    has: page.getByLabel("Judul grafik", { exact: true }),
  });
  await custom.locator("summary").click();
  await custom
    .getByLabel("Judul grafik", { exact: true })
    .fill("TEST_ONLY engagement per platform");
  await custom
    .getByRole("combobox", { name: "Dimensi grafik", exact: true })
    .selectOption("platform");
  await custom
    .getByRole("combobox", { name: "Metric grafik", exact: true })
    .selectOption("engagement");
  await custom
    .getByRole("combobox", { name: "Agregasi grafik", exact: true })
    .selectOption("sum");
  await custom.getByLabel("Label sumbu X", { exact: true }).fill("Platform sumber");
  await custom.getByLabel("Label sumbu Y", { exact: true }).fill("Engagement aktual");
  await custom.getByRole("checkbox", { name: "Tampilkan legenda grafik", exact: true }).uncheck();
  await custom.getByRole("checkbox", { name: "Urutkan grafik terbesar dahulu", exact: true }).uncheck();
  await page.getByRole("checkbox", { name: "text", exact: true }).check();
  await page.getByLabel("Isi catatan dashboard").fill("TEST_ONLY catatan metodologi <b>plaintext</b>");
  await page
    .getByRole("button", { name: "Simpan dashboard", exact: true })
    .click();
  await expect(
    page.getByRole("heading", {
      name: "TEST_ONLY engagement per platform",
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.locator(".v2-notice")).toContainText("Perubahan disimpan.");
  await expect(
    page.getByLabel("Dashboard tersimpan V2").locator("option"),
  ).toHaveCount(2);
  await page.getByLabel("Dashboard tersimpan V2").selectOption({ index: 1 });
  await expect(page.getByLabel("Judul dashboard")).toHaveValue(
    "Dashboard analitik",
  );
  await expect(page.getByLabel("Isi catatan dashboard")).toHaveValue("TEST_ONLY catatan metodologi <b>plaintext</b>");
  await expect(page.getByRole("region", { name: "Catatan dashboard" })).toContainText("<b>plaintext</b>");
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "ML Studio", exact: true })
    .click();
  await page.getByRole("button", { name: "Jalankan training" }).click();
  await expect(
    page.getByRole("heading", { name: "forecast · succeeded" }),
  ).toBeVisible({ timeout: 90000 });
  await expect(page.locator(".v2-stats")).toContainText("rmse");
  const schedules = page.getByRole("region", { name: "Jadwal training ML" });
  await schedules
    .getByLabel("Nama jadwal ML")
    .fill("TEST_ONLY recurring forecast");
  await schedules
    .getByRole("button", { name: "Simpan jadwal ML", exact: true })
    .click();
  await expect(
    schedules.getByRole("heading", { name: "TEST_ONLY recurring forecast" }),
  ).toBeVisible();
  await expect(schedules).toContainText("Pemicu: succeeded", {
    timeout: 60000,
  });
  await schedules
    .getByRole("button", { name: "Jeda jadwal ML", exact: true })
    .click();
  await expect(
    schedules.getByRole("button", { name: "Aktifkan jadwal ML", exact: true }),
  ).toBeVisible();
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "AI Model Settings", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "OpenAI-compatible provider" }),
  ).toBeVisible();
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "User Management", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Provisioning akun", exact: true }),
  ).toBeVisible();
  await page.getByLabel("name", { exact: true }).fill("TEST_ONLY provisioned");
  await page
    .getByLabel("username", { exact: true })
    .fill("test-browser-provisioned");
  await page
    .getByLabel("email", { exact: true })
    .fill("provisioned@example.test");
  await page
    .getByLabel("password", { exact: true })
    .fill("TEST_ONLY_Provision_Password_2026!");
  await page.getByRole("button", { name: "Buat akun", exact: true }).click();
  const provisioned = page
    .locator(".v2-table tbody tr")
    .filter({ hasText: "test-browser-provisioned" });
  await expect(provisioned).toBeVisible();
  await provisioned
    .getByRole("button", { name: "Reset password", exact: true })
    .click();
  await page
    .getByLabel("Password awal baru")
    .fill("TEST_ONLY_Reset_Password_2026!");
  await page.getByRole("button", { name: "Reset dan cabut sesi" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "Overview", exact: true })
    .click();
  await expect(page.locator(".v2-kpis")).toBeVisible();
  await page.screenshot({
    path: "../.local/rc-evidence/v2-admin-overview-test-only.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() =>
      page.evaluate(() =>
        Array.from(document.querySelectorAll("*"))
          .filter((e) => e.getBoundingClientRect().right > innerWidth + 1)
          .slice(0, 15)
          .map(
            (e) =>
              `${e.tagName}.${e.className} ${Math.round(e.getBoundingClientRect().width)}`,
          ),
      ),
    )
    .toEqual([]);
  await page.screenshot({
    path: "../.local/rc-evidence/v2-admin-mobile-test-only.png",
    fullPage: true,
  });
  expect(errors).toEqual([]);
});

test("TEST_ONLY: connector hingga preparation, EDA, AI, ML, dashboard dan laporan", async ({
  page,
}) => {
  test.setTimeout(240000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await enter(page, "alfin-admin", updated);
  const sidebar = page.locator(".v2-sidebar");
  await sidebar
    .getByRole("button", { name: "Global Data Source Settings", exact: true })
    .click();
  await page
    .getByLabel("Nama connector", { exact: true })
    .fill("TEST_ONLY browser source");
  await page.getByLabel("Konfigurasi sumber (JSON)").fill(
    JSON.stringify({
      url: "https://www.googleapis.com/pantau-test-fixture",
      records_path: "items",
      authentication: "none",
    }),
  );
  await page.getByLabel("Diaktifkan untuk proyek").check();
  await page
    .getByRole("button", { name: "Tambah connector", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "TEST_ONLY browser source · rest" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Tes koneksi", exact: true }).click();
  await expect(page.locator(".v2-notice")).toContainText(
    "Tes koneksi menerima respons sumber",
  );
  await sidebar.getByRole("button", { name: "Proyek", exact: true }).click();
  await page
    .getByLabel("Nama workspace", { exact: true })
    .fill("TEST_ONLY full workflow");
  await page
    .getByRole("button", { name: "Buat workspace", exact: true })
    .click();
  await expect(
    page.getByLabel("Workspace V2").locator("option:checked"),
  ).toHaveText("TEST_ONLY full workflow");
  await page
    .getByLabel("Nama proyek", { exact: true })
    .fill("TEST_ONLY end to end");
  await page.getByRole("button", { name: "Buat proyek", exact: true }).click();
  await expect(
    page.getByLabel("Proyek V2").locator("option:checked"),
  ).toHaveText("TEST_ONLY end to end");
  await sidebar
    .getByRole("button", { name: "Data Sources", exact: true })
    .click();
  await page
    .getByLabel("Connector aktif")
    .selectOption({ label: "TEST_ONLY browser source · rest" });
  await page
    .getByLabel("Nama sumber proyek")
    .fill("TEST_ONLY collected records");
  await page
    .getByRole("button", { name: "Hubungkan sumber", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "TEST_ONLY collected records" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Sinkronisasi sekarang", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "sync · succeeded" }),
  ).toBeVisible({ timeout: 45000 });
  await page.getByRole("button", { name: "Muat ulang", exact: true }).click();
  await expect(
    page.getByLabel("Dataset V2").locator("option:checked"),
  ).toContainText("TEST_ONLY collected records");
  await sidebar
    .getByRole("button", { name: "Data Preparation", exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Langkah", exact: true })
    .selectOption("calculate");
  await page
    .getByRole("combobox", { name: "Kolom langkah", exact: true })
    .fill("double_value");
  await page.getByLabel("Nilai / ekspresi", { exact: true }).fill("value * 2");
  await page
    .getByRole("button", { name: "Tambahkan langkah", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Preview pipeline", exact: true })
    .click();
  await expect(page.locator(".v2-json")).toContainText('"persisted": false');
  await page
    .getByRole("button", { name: "Simpan hasil pipeline", exact: true })
    .click();
  await expect(
    page.getByLabel("Dataset V2").locator("option:checked"),
  ).toContainText("v2");
  await sidebar
    .getByRole("button", { name: "Exploratory Data Analysis", exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Kolom EDA", exact: true })
    .selectOption("value");
  await expect(page.locator(".v2-stats")).toContainText("numeric_count");
  await expect(page.locator(".v2-stats")).toContainText("60");
  const workflowDataset = await page.getByLabel("Dataset V2").inputValue();
  await sidebar
    .getByRole("button", { name: "Visualization Studio", exact: true })
    .click();
  await page.getByLabel("Dimensi visualisasi").selectOption("platform");
  await expect(page.locator("canvas").first()).toBeVisible();
  for (const type of [
    "bar",
    "horizontal_bar",
    "line",
    "area",
    "pie",
    "donut",
    "radar",
    "gauge",
    "funnel",
    "treemap",
    "waterfall",
    "table",
    "pivot",
  ]) {
    await page.getByLabel("Jenis visualisasi").selectOption(type);
    await expect(
      page.getByRole("heading", {
        name: "Visualization Studio",
        exact: true,
        level: 2,
      }),
    ).toBeVisible();
  }
  await sidebar
    .getByRole("button", { name: "AI Model Settings", exact: true })
    .click();
  await expect(
    page.getByLabel("Workspace V2").locator("option:checked"),
  ).toHaveText("TEST_ONLY full workflow");
  await expect(
    page.getByLabel("Proyek V2").locator("option:checked"),
  ).toHaveText("TEST_ONLY end to end");
  await page
    .getByLabel("name", { exact: true })
    .fill("TEST_ONLY Analyst fixture");
  await page
    .getByLabel("model_id", { exact: true })
    .fill("TEST_ONLY_Analyst_Protocol");
  await page
    .getByLabel("api_key", { exact: true })
    .fill("TEST_ONLY_NOT_A_LIVE_KEY");
  await page
    .getByRole("button", { name: "Simpan provider", exact: true })
    .click();
  const provider = page.locator(".v2-card").filter({
    has: page.getByRole("heading", { name: "TEST_ONLY Analyst fixture" }),
  });
  await provider.getByRole("button", { name: "Aktifkan", exact: true }).click();
  await sidebar
    .getByRole("button", { name: "AI Assistant", exact: true })
    .click();
  await page.getByLabel("Model analyst").selectOption({
    label: "TEST_ONLY Analyst fixture · TEST_ONLY_Analyst_Protocol",
  });
  await expect(page.getByLabel("Dataset V2")).toHaveValue(workflowDataset);
  await page
    .getByLabel("Tujuan atau revisi analisis")
    .fill("Ringkas dataset dan buat dashboard berdasarkan metrik aktual.");
  await page
    .getByLabel("Buat dashboard dari rekomendasi yang tervalidasi")
    .check();
  await page
    .getByRole("button", { name: "Jalankan analyst", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Temuan terverifikasi" }),
  ).toBeVisible();
  await expect(page.locator(".v2-chat-turn .v2-stats")).toContainText("60");
  await page
    .getByLabel("Buat dashboard dari rekomendasi yang tervalidasi")
    .uncheck();
  await page
    .getByLabel("Tujuan atau revisi analisis")
    .fill("TEST_ONLY preparation preview");
  await page
    .getByRole("button", { name: "Jalankan analyst", exact: true })
    .click();
  const proposal = page.getByRole("region", {
    name: "Usulan preparation analyst",
  });
  await expect(proposal).toContainText("awaiting_user_approval");
  await proposal
    .getByRole("button", {
      name: "Setujui preparation dan buat revisi",
      exact: true,
    })
    .click();
  await expect(proposal).toContainText("applied");
  await sidebar.getByRole("button", { name: "AI Insights", exact: true }).click();
  await page.getByRole("combobox", { name: "Model", exact: true }).selectOption({
    label: "TEST_ONLY Analyst fixture · TEST_ONLY_Analyst_Protocol",
  });
  const insightSchedule = page.getByRole("region", { name: "Jadwal AI Insight", exact: true });
  await insightSchedule.getByLabel("Nama jadwal AI Insight").fill("TEST_ONLY scheduled insight");
  await insightSchedule.getByRole("button", { name: "Simpan jadwal AI Insight", exact: true }).click();
  await expect(insightSchedule).toContainText("Pemicu: succeeded", { timeout: 45000 });
  const insightHistory = page.locator(".v2-card").filter({
    has: page.getByRole("heading", { name: "Riwayat insight tersimpan", exact: true }),
  }).last();
  await expect(insightHistory).toContainText("TEST_ONLY scheduled insight");
  await insightSchedule.getByRole("button", { name: "Jeda jadwal AI Insight", exact: true }).click();
  await expect(insightSchedule).toContainText("Dijeda");
  await sidebar.getByRole("button", { name: "ML Studio", exact: true }).click();
  await page.getByLabel("Algoritma ML").selectOption("moving_average");
  await page
    .getByRole("button", { name: "Jalankan training", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "forecast · succeeded" }),
  ).toBeVisible({ timeout: 90000 });
  await sidebar
    .getByRole("button", { name: "Dashboard Builder", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Simpan dashboard", exact: true })
    .click();
  await expect(
    page.getByLabel("Dashboard tersimpan V2").locator("option"),
  ).toHaveCount(3);
  await page.getByLabel("Lebar sentiment").selectOption("2");
  await page
    .getByRole("button", { name: "Simpan dashboard", exact: true })
    .click();
  await expect(page.locator(".v2-notice")).toContainText("Perubahan disimpan.");
  const dashboardPdf = page.waitForEvent("download");
  await page
    .getByRole("link", { name: "Ekspor laporan dashboard PDF", exact: true })
    .click();
  expect((await dashboardPdf).suggestedFilename()).toBe("pantau-dashboard.pdf");
  await sidebar.getByRole("button", { name: "Reports", exact: true }).click();
  await page.getByLabel("Nama workflow").fill("TEST_ONLY final report");
  await page
    .getByRole("button", { name: "Simpan workflow", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "TEST_ONLY final report" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Jalankan workflow", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "report · succeeded" }),
  ).toBeVisible({ timeout: 45000 });
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Unduh PDF", exact: true }).click();
  expect((await download).suggestedFilename()).toMatch(/\.pdf$/);
  await page
    .getByRole("textbox", { name: "Pencarian global", exact: true })
    .fill("TEST_ONLY collected records");
  await page
    .locator(".v2-search-results")
    .getByRole("button", { name: /TEST_ONLY collected records/ })
    .click();
  await expect(
    page.getByRole("heading", { name: "Preview dataset", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("combobox", { name: "Urutkan record", exact: true })
    .selectOption("value");
  await page
    .getByRole("combobox", { name: "Tipe pengurutan", exact: true })
    .selectOption("numeric");
  await page.getByLabel("Urutan menurun", { exact: true }).check();
  await expect(page.locator(".v2-table tbody tr").first()).toContainText("184");
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await expect
      .poll(() =>
        page.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      )
      .toBe(true);
    await page.screenshot({
      path: `../.local/rc-evidence/v2-records-${width}-test-only.png`,
      fullPage: true,
    });
  }
  await page
    .getByRole("button", { name: "Buka navigasi", exact: true })
    .click();
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "Overview", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Overview", exact: true, level: 1 }),
  ).toBeVisible();
  await page.screenshot({
    path: "../.local/rc-evidence/v2-complete-flow-report-test-only.png",
    fullPage: true,
  });
  expect(errors).toEqual([]);
});
test("User: protected workspace, force password, no admin permissions", async ({
  page,
}) => {
  await page.goto("/app/v2/admin-users");
  await expect(
    page.getByRole("heading", { name: "Masuk ke Pantau" }),
  ).toBeVisible();
  expect((await page.request.get("/v1/workspaces")).status()).toBe(401);
  await enter(page, "alfin-user");
  await change(page);
  await enter(page, "alfin-user", updated);
  await expect(
    page.getByRole("heading", { name: "Overview", exact: true }),
  ).toBeVisible();
  await expect(
    page
      .locator(".v2-sidebar")
      .getByRole("button", { name: "AI Model Settings" }),
  ).toHaveCount(0);
  expect((await page.request.get("/v1/admin/ai-providers")).status()).toBe(403);
  expect((await page.request.get("/v1/admin/users")).status()).toBe(403);
  await page.getByRole("button", { name: "Keluar", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Masuk ke Pantau" }),
  ).toBeVisible();
  expect((await page.request.get("/v1/workspaces")).status()).toBe(401);
});
test("Workspace dan dataset baru tetap terpilih; CSV raw dan revisi transform tersimpan", async ({
  page,
}) => {
  const headers = { Origin: "http://127.0.0.1:5174" };
  let signed = await page.request.post("/v1/auth/login", {
    headers,
    data: { identifier: "alfin-admin", password: updated },
  });
  if (signed.status() !== 200) {
    signed = await page.request.post("/v1/auth/login", {
      headers,
      data: { identifier: "alfin-admin", password: initial },
    });
    expect(signed.status()).toBe(200);
    await page.request.post("/v1/auth/change-password", {
      headers,
      data: { current_password: initial, new_password: updated },
    });
    signed = await page.request.post("/v1/auth/login", {
      headers,
      data: { identifier: "alfin-admin", password: updated },
    });
  }
  expect(signed.status()).toBe(200);
  await page.goto("/app/v2/projects");
  await page
    .getByLabel("Nama workspace", { exact: true })
    .fill("TEST_ONLY V2 Created Workspace");
  await page
    .getByRole("button", { name: "Buat workspace", exact: true })
    .click();
  await expect(
    page.getByLabel("Workspace V2").locator("option:checked"),
  ).toHaveText("TEST_ONLY V2 Created Workspace");
  const createdWorkspace = await page.getByLabel("Workspace V2").inputValue();
  await page
    .getByLabel("Nama proyek", { exact: true })
    .fill("TEST_ONLY V2 Created Project");
  const projectRequest = page.waitForRequest((request) => request.url().endsWith("/v1/projects") && request.method() === "POST");
  await page.getByRole("button", { name: "Buat proyek", exact: true }).click();
  expect((await projectRequest).postDataJSON().workspace_id).toBe(createdWorkspace);
  await expect(
    page.getByLabel("Proyek V2").locator("option:checked"),
  ).toHaveText("TEST_ONLY V2 Created Project");
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "Datasets", exact: true })
    .click();
  await page.getByLabel("File dataset").setInputFiles({
    name: "TEST_ONLY_import.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      "reference,price\n001,10\n001,10\n9007199254740993,20\n",
    ),
  });
  await page
    .getByRole("checkbox", {
      name: "Saya memiliki hak untuk memproses data ini.",
    })
    .check();
  await page
    .getByRole("button", { name: "Impor dataset", exact: true })
    .click();
  await expect(
    page.getByLabel("Dataset V2").locator("option:checked"),
  ).toContainText("TEST_ONLY_import.csv");
  await expect(page.locator(".v2-table tbody tr")).toHaveCount(3);
  await expect(page.locator(".v2-table")).toContainText("9007199254740993");
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "Data Preparation", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Buat revisi baru", exact: true })
    .click();
  await expect(page.locator(".v2-provenance")).toContainText("revisi 2");
  await page
    .locator(".v2-sidebar")
    .getByRole("button", { name: "Datasets", exact: true })
    .click();
  await expect(page.locator(".v2-table tbody tr")).toHaveCount(2);
});

test("Kontrol akses proyek: owner menyimpan grant; viewer melihat pengaturan hanya baca", async ({ page, browser }) => {
  const headers = { Origin: "http://127.0.0.1:5174" };
  expect((await page.request.post("/v1/auth/login", { headers, data: { identifier: "alfin-admin", password: updated } })).status()).toBe(200);
  const users = await (await page.request.get("/v1/admin/users?search=alfin-user")).json();
  const subject = users.find((user: { username: string }) => user.username === "alfin-user").subject;
  const workspace = await (await page.request.post("/v1/workspaces", { headers, data: { name: "TEST_ONLY ACL Workspace" } })).json();
  expect((await page.request.post(`/v1/workspaces/${workspace.id}/members`, { headers, data: { subject, role: "analyst" } })).status()).toBe(201);
  const project = await (await page.request.post("/v1/projects", { headers, data: { workspace_id: workspace.id, name: "TEST_ONLY ACL Project" } })).json();
  await page.goto("/app/v2/projects");
  await page.getByLabel("Workspace V2").selectOption(workspace.id);
  await page.getByLabel("Proyek V2").selectOption(project.id);
  const access = page.getByRole("region", { name: "Kontrol akses proyek" });
  await access.getByRole("checkbox", { name: "Batasi proyek ke anggota terpilih" }).check();
  await access.getByLabel("Izin proyek TEST_ONLY alfin-user").selectOption("viewer");
  await access.getByRole("button", { name: "Simpan izin proyek" }).click();
  await expect(access.getByRole("status")).toContainText("Izin proyek disimpan");
  const userContext = await browser.newContext({ baseURL: "http://127.0.0.1:5174" });
  const viewer = await userContext.newPage();
  await enter(viewer, "alfin-user", updated);
  await viewer.goto("/app/v2/projects");
  await viewer.getByLabel("Workspace V2").selectOption(workspace.id);
  await viewer.getByLabel("Proyek V2").selectOption(project.id);
  await expect(viewer.getByText("Akses efektif Anda: viewer")).toBeVisible();
  await expect(viewer.getByLabel("Nama proyek aktif")).toBeDisabled();
  await expect(viewer.getByRole("button", { name: "Simpan izin proyek" })).toHaveCount(0);
  expect((await viewer.request.post(`/v1/projects/${project.id}/ml-runs`, { headers, data: { dataset_id: "00000000-0000-0000-0000-000000000001", revision_id: "00000000-0000-0000-0000-000000000002", kind: "forecast" } })).status()).toBe(404);
  await userContext.close();
});

test("TEST_ONLY: seluruh jenis grafik merender data numerik, hubungan, waktu dan geografi", async ({ page }) => {
  test.setTimeout(240000);
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  // This test checks local geometry/layers; it does not test live OSM tile delivery.
  await page.route("https://*.tile.openstreetmap.org/**", (route) => route.abort());
  await enter(page, "alfin-admin", updated);
  const headers = { Origin: "http://127.0.0.1:5174" };
  const workspace = await page.request.post("/v1/workspaces", { headers, data: { name: "TEST_ONLY all charts" } });
  expect(workspace.status()).toBe(201);
  const wid = (await workspace.json()).id;
  const project = await page.request.post("/v1/projects", { headers, data: { workspace_id: wid, name: "TEST_ONLY chart matrix" } });
  expect(project.status()).toBe(201);
  const pid = (await project.json()).id;
  const rows = Array.from({ length: 48 }, (_, index) => ({
    value: index + 1, x: index, group: index % 2 ? "Aspek A" : "Aspek B",
    platform: index % 2 ? "Source A" : "Source B", topic: "Topic " + index % 3,
    text: "TEST_ONLY layanan produk pengalaman kualitas", sentiment: index % 2 ? "positive" : "negative",
    date: `2026-10-${String(1 + Math.floor(index / 2)).padStart(2, "0")}`,
    published_at: `2026-10-${String(1 + Math.floor(index / 2)).padStart(2, "0")}T${index % 2 ? "15" : "09"}:00:00+07:00`,
    latitude: -6.2 + index / 10000, longitude: 106.8 + index / 10000, province: "DKI Jakarta",
  }));
  const imported = await page.request.post(`/v1/projects/${pid}/datasets/import`, { headers,
    multipart: { file: { name: "test-only-charts.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(rows)) } },
  });
  expect(imported.status()).toBe(201);
  const dataset = await imported.json();
  await page.goto(`/app/v2/visualizations?workspace=${wid}&project=${pid}&dataset=${dataset.dataset_id}`);
  await expect(page.getByLabel("Dataset V2")).toHaveValue(dataset.dataset_id);
  const panel = page.locator("section").filter({ has: page.getByRole("heading", { name: "Visualization Studio", exact: true, level: 2 }) }).last();
  const results: string[] = [];
  for (const type of chartTypes) {
    await test.step(type, async () => {
    await page.getByLabel("Jenis visualisasi").selectOption(type);
    const numeric = ["scatter", "bubble"].includes(type);
    const dimension = numeric ? "x" : type === "wordcloud" ? "text" : type === "candlestick" ? "published_at" : type === "calendar_heatmap" ? "date" : "platform";
    await page.getByLabel("Dimensi visualisasi").selectOption(dimension);
    await page.getByLabel("Metric visualisasi").selectOption("value");
    await page.getByLabel("Grouping visualisasi").selectOption(["grouped_bar", "stacked_bar", "heatmap", "sankey", "sunburst", "network", "pivot"].includes(type) ? "group" : "");
    await page.getByLabel("Agregasi visualisasi").selectOption("sum");
    await expect(panel).toContainText("48 record setelah filter");
    await expect(panel.getByRole("alert")).toHaveCount(0);
    if (["geographic", "choropleth", "geographic_heatmap", "marker_map"].includes(type)) {
      await expect(panel.getByLabel("Peta geografis dataset")).toBeVisible();
      await expect(panel.locator(".leaflet-overlay-pane").locator("path").first()).toBeVisible();
    } else if (["table", "pivot"].includes(type)) {
      await expect(panel.locator("tbody tr").first()).toBeVisible();
    } else if (type === "kpi") {
      await expect(panel.locator(".v2-kpis article").first()).toBeVisible();
    } else {
      await expect(panel.locator("canvas").first()).toBeVisible();
    }
    results.push(type);
    });
  }
  expect(results).toHaveLength(31);
  expect(errors).toEqual([]);
});

test("Analisis percakapan: periode, filter, provenance, ekspor dan tiga viewport", async ({ page, browser }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", message => { if (message.type() === "error" && message.text().includes("same key")) errors.push("React duplicate key"); });
  const headers = { Origin: "http://127.0.0.1:5174" };
  let signed = await page.request.post("/v1/auth/login", { headers,
    data: { identifier: "alfin-admin", password: updated } });
  if (signed.status() !== 200) {
    signed = await page.request.post("/v1/auth/login", { headers,
      data: { identifier: "alfin-admin", password: initial } });
    expect(signed.status()).toBe(200);
    expect((await page.request.post("/v1/auth/change-password", { headers,
      data: { current_password: initial, new_password: updated } })).status()).toBe(200);
    signed = await page.request.post("/v1/auth/login", { headers,
      data: { identifier: "alfin-admin", password: updated } });
  }
  expect(signed.status()).toBe(200);
  const workspace = await page.request.post("/v1/workspaces", { headers,
    data: { name: "TEST_ONLY social analytics" } });
  expect(workspace.status()).toBe(201);
  const wid = (await workspace.json()).id;
  const project = await page.request.post("/v1/projects", { headers,
    data: { workspace_id: wid, name: "TEST_ONLY comparison", timezone: "Asia/Jakarta" } });
  expect(project.status()).toBe(201);
  const pid = (await project.json()).id;
  const rows = [
    { published_at: "2026-10-06T12:00:00+07:00", sentiment: "negative", engagement: 10 },
    { published_at: "2026-10-07T12:00:00+07:00", sentiment: "positive", engagement: 5 },
    { published_at: "2026-10-07T17:00:00Z", sentiment: "positive", engagement: 0 },
    { published_at: "2026-10-08T16:59:59Z", sentiment: "negative", engagement: 20 },
    { published_at: "2026-10-08T17:00:00Z", sentiment: "neutral", engagement: null },
    { published_at: "2026-10-09T17:00:00Z", sentiment: "positive", engagement: 99 },
    { published_at: null, sentiment: null, engagement: 50 },
    { published_at: "2026-10-08T10:00:00+07:00", sentiment: "pending", engagement: -2 },
  ].map((row, index) => ({ ...row, platform: [1, 4].includes(index) ? "YouTube" : "TikTok",
    topic: "layanan", entity: index === 3 ? "Brand B" : "Brand A",
    author: "TEST_ONLY author",
    text: "Brand #Pantau #Pantau layanan layanan" + (index === 2 ? ' <img src=x onerror="window.pwned=1">' : "") }));
  const imported = await page.request.post(`/v1/projects/${pid}/datasets/import`, { headers,
    multipart: { file: { name: "TEST_ONLY-social.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(rows)) } } });
  expect(imported.status()).toBe(201);
  const dataset = await imported.json();
  const base = `/v1/projects/${pid}/datasets/${dataset.dataset_id}`;
  let queries = 0;
  page.on("request", request => { if (request.url().includes("/social-analytics?")) queries += 1; });
  await page.goto(`/app/v2/sentiment?workspace=${wid}&project=${pid}&dataset=${dataset.dataset_id}`);
  const panel = page.getByRole("region", { name: "Analisis percakapan dan perbandingan", exact: true });
  await expect(panel.locator(".v2-provenance")).toContainText(dataset.revision_id);
  const priorQueries = queries;
  await panel.getByLabel("Tanggal mulai percakapan").fill("2026-10-08");
  await panel.getByLabel("Tanggal akhir percakapan").fill("2026-10-09");
  await panel.getByLabel("Keyword percakapan").fill("brand,layanan");
  expect(queries).toBe(priorQueries);
  await panel.getByRole("button", { name: "Terapkan analisis percakapan" }).click();
  await expect(panel).toContainText("pembanding: 2026-10-06");
  await expect(panel.locator(".v2-kpis article").first()).toHaveText("Record periode aktif4");
  await expect(panel.getByRole("heading", { name: "Share of voice entitas" })).toBeVisible();
  await expect(panel).toContainText("Label posting tidak disalin");
  await expect(panel.getByRole("heading", { name: "Ranking akun sumber berlabel" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Jalankan inference sentimen", exact: true })).toBeEnabled();
  await expect(panel.getByRole("heading", { name: "Sentimen per keyword" })).toBeVisible();
  const positive = panel.locator("section").filter({ has: page.getByRole("heading", { name: "Konten positif teratas", exact: true }) }).last();
  await expect(positive.locator("tbody tr").first()).toContainText("<img src=x");
  await expect(positive.locator("img")).toHaveCount(0);
  expect(await page.evaluate(() => (window as Window & { pwned?: number }).pwned)).toBeUndefined();
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await panel.scrollIntoViewIfNeeded();
    await expect(panel.locator("canvas").first()).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth), { message: `page overflow at ${width}px`, timeout: 3000 }).toBeLessThanOrEqual(width + 1);
    await page.screenshot({ path: `../.local/rc-evidence/social-analytics-${width}.png`, fullPage: true });
  }
  await panel.getByLabel("Platform percakapan").fill("TikTok");
  await panel.getByRole("button", { name: "Terapkan analisis percakapan" }).click();
  await expect(panel.locator(".v2-kpis article").first()).toHaveText("Record periode aktif3");
  const download = page.waitForEvent("download");
  await panel.getByRole("button", { name: "Ekspor analisis percakapan JSON" }).click();
  const stream = await (await download).createReadStream();
  expect(stream).not.toBeNull();
  const chunks: Buffer[] = [];
  for await (const chunk of stream!) chunks.push(Buffer.from(chunk));
  const exported = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  expect(exported.revision_id).toBe(dataset.revision_id);
  expect(exported.counts.total).toBe(3);
  expect(exported.comparison.previous.total).toBe(1);
  expect(exported.applied_filters).toEqual({ platform: "TikTok" });
  expect(exported.keywords.brand.total).toBe(3);
  const persisted = await (await page.request.get(base + "/records?limit=20")).json();
  expect(persisted.total).toBe(8);
  const users = await (await page.request.get("/v1/admin/users?search=alfin-user")).json();
  const subject = users.find((user: { username: string }) => user.username === "alfin-user").subject;
  expect((await page.request.post(`/v1/workspaces/${wid}/members`, { headers,
    data: { subject, role: "viewer" } })).status()).toBe(201);
  const viewerContext = await browser.newContext({ baseURL: "http://127.0.0.1:5174" });
  const viewer = await viewerContext.newPage();
  let viewerLogin = await viewer.request.post("/v1/auth/login", { headers,
    data: { identifier: "alfin-user", password: updated } });
  if (viewerLogin.status() !== 200) {
    viewerLogin = await viewer.request.post("/v1/auth/login", { headers,
      data: { identifier: "alfin-user", password: initial } });
    expect(viewerLogin.status()).toBe(200);
    expect((await viewer.request.post("/v1/auth/change-password", { headers,
      data: { current_password: initial, new_password: updated } })).status()).toBe(200);
    viewerLogin = await viewer.request.post("/v1/auth/login", { headers,
      data: { identifier: "alfin-user", password: updated } });
  }
  expect(viewerLogin.status()).toBe(200);
  await viewer.goto(`/app/v2/sentiment?workspace=${wid}&project=${pid}&dataset=${dataset.dataset_id}`);
  await expect(viewer.getByRole("region", { name: "Analisis percakapan dan perbandingan", exact: true }).locator(".v2-kpis article").first()).toBeVisible();
  await expect(viewer.getByRole("button", { name: "Jalankan inference sentimen", exact: true })).toBeDisabled();
  await expect(viewer.getByRole("button", { name: "Koreksi record 1", exact: true })).toBeDisabled();
  expect((await viewer.request.post(base + "/sentiment-corrections", { headers,
    data: { revision_id: dataset.revision_id, row_number: 1, label: "positive", reason: "TEST_ONLY denied" } })).status()).toBe(403);
  await viewerContext.close();
  expect(errors).toEqual([]);
});


test("Social Listening tersedia pada proyek dan menampilkan sumber terhubung", async ({ page }) => {
  const headers = { Origin: "http://127.0.0.1:5174" };
  let login = await page.request.post("/v1/auth/login", {headers, data: {identifier: "alfin-admin", password: updated}});
  if (login.status() !== 200) {
    login = await page.request.post("/v1/auth/login", {headers, data: {identifier: "alfin-admin", password: initial}});
    expect(login.status()).toBe(200);
    expect((await page.request.post("/v1/auth/change-password", {headers, data: {current_password: initial, new_password: updated}})).status()).toBe(200);
    login = await page.request.post("/v1/auth/login", {headers, data: {identifier: "alfin-admin", password: updated}});
  }
  expect(login.status()).toBe(200);
  await page.goto("/app/v2/listening");
  await expect(page.getByRole("heading", { name: "Social Listening & Data Sources" })).toBeVisible();
  await expect(page.getByLabel("Connector aktif")).toBeVisible();
  await expect(page.getByLabel("Interval sinkronisasi (detik; kosong=manual)")).toBeVisible();
  await page.screenshot({path: "../.local/rc-evidence/social-listening-page.png", fullPage: true});
});

test("Tampilan workspace responsif dan navigasi mobile", async ({ page }) => {
  const headers = { Origin: "http://127.0.0.1:5174" };
  let login = await page.request.post("/v1/auth/login", {headers, data: {identifier: "alfin-admin", password: updated}});
  if (login.status() !== 200) {
    login = await page.request.post("/v1/auth/login", {headers, data: {identifier: "alfin-admin", password: initial}});
    expect(login.status()).toBe(200);
    expect((await page.request.post("/v1/auth/change-password", {headers, data: {current_password: initial, new_password: updated}})).status()).toBe(200);
    login = await page.request.post("/v1/auth/login", {headers, data: {identifier: "alfin-admin", password: updated}});
  }
  expect(login.status()).toBe(200);
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/app/v2/overview");
    await expect(page.getByRole("heading", {name: "Overview", exact: true})).toBeVisible();
    await expect(page.getByLabel("Workspace V2")).toBeVisible();
    await expect(page.getByLabel("Dataset V2")).toHaveValue(/.+/);
    await expect(page.locator(".v2-kpis .v2-card").first()).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
    await page.screenshot({path: `../.local/rc-evidence/ux-overview-${width}.png`, fullPage: true});
    if (width === 390) {
      await page.getByRole("button", {name: "Buka navigasi"}).click();
      await expect(page.locator(".v2-sidebar.open")).toBeVisible();
      await page.locator(".v2-sidebar.open").getByRole("button", {name: "Tutup navigasi"}).click();
      await expect(page.locator(".v2-sidebar.open")).toHaveCount(0);
      await page.getByRole("button", {name: "Buka navigasi"}).click();
    }
    const socialGroup = page.locator(".v2-sidebar").getByRole("button", {name: "Social intelligence", exact: true});
    if (await socialGroup.getAttribute("aria-expanded") === "false") await socialGroup.click();
    await page.locator(".v2-sidebar").getByRole("button", {name: "Social Listening", exact: true}).click();
    await expect(page.getByRole("heading", {name: "Social Listening & Data Sources"})).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
    await page.screenshot({path: `../.local/rc-evidence/ux-listening-${width}.png`, fullPage: true});
  }
  await page.getByRole("button", {name: "Tema gelap"}).click();
  await expect(page.locator(".v2-app.dark")).toBeVisible();
  await page.screenshot({path: "../.local/rc-evidence/ux-listening-dark-390.png", fullPage: true});
  expect(errors).toEqual([]);
});

test("Redesign: alur dataset, sumber, analisis, AI dan tiga viewport TEST_ONLY", async ({ page }) => {
  const headers = { Origin: "http://127.0.0.1:5174" };
  let login = await page.request.post("/v1/auth/login", {headers, data: {identifier: "alfin-admin", password: updated}});
  if (login.status() !== 200) {
    login = await page.request.post("/v1/auth/login", {headers, data: {identifier: "alfin-admin", password: initial}});
    expect(login.status()).toBe(200);
    expect((await page.request.post("/v1/auth/change-password", {headers, data: {current_password: initial, new_password: updated}})).status()).toBe(200);
    login = await page.request.post("/v1/auth/login", {headers, data: {identifier: "alfin-admin", password: updated}});
  }
  expect(login.status()).toBe(200);
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({width, height: 900});
    await page.goto("/app/v2/datasets");
    await expect(page.getByRole("heading", {name: "Dataset workspace"})).toBeVisible();
    await expect(page.getByLabel("Dataset V2")).toHaveValue(/.+/);
    await page.getByLabel("Cari dataset").fill("tidak ada dataset xyz");
    await expect(page.getByText("Dataset tidak ditemukan.")).toBeVisible();
    await page.getByLabel("Cari dataset").clear();
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width + 1);
    await page.screenshot({path: `../.local/rc-evidence/redesign-dataset-${width}.png`, fullPage: true});
  }
  await page.setViewportSize({width: 1440, height: 900});
  await page.getByRole("button", {name: "Analisis data", exact: true}).click();
  await expect(page.getByRole("heading", {name: "Exploratory Data Analysis", exact: true}).first()).toBeVisible();
  await page.getByRole("button", {name: "Visualisasi", exact: true}).click();
  await expect(page.getByRole("heading", {name: "Visualization Studio", exact: true}).first()).toBeVisible();
  await expect(page.getByLabel("Jenis visualisasi")).toBeVisible();
  await page.screenshot({path: "../.local/rc-evidence/redesign-visualization-1440.png", fullPage: true});
  await page.getByRole("button", {name: "Tanya AI", exact: true}).click();
  await expect(page.getByRole("heading", {name: "AI Data Analyst & Insight Builder"})).toBeVisible();
  await page.getByRole("button", {name: "Ringkas pola utama dalam dataset ini"}).click();
  await expect(page.getByLabel("Tujuan atau revisi analisis")).toHaveValue("Ringkas pola utama dalam dataset ini");
  await page.screenshot({path: "../.local/rc-evidence/redesign-ai-1440.png", fullPage: true});
  for (const route of ["overview", "projects", "sources", "listening", "sentiment", "prepare", "pipelines", "eda", "geography", "visualizations", "scenarios", "ml", "assistant", "insight", "dashboards", "reports", "alerts", "profile", "admin-system", "admin-users", "admin-ai"]) {
    await page.goto(`/app/v2/${route}`);
    await expect(page.locator(".v2-content h1")).toBeVisible();
    await expect(page.locator(".v2-content")).not.toContainText("403 — akses Admin diperlukan.");
  }
  expect(errors).toEqual([]);
});

test("Sidebar: hover, keyboard dan layar sentuh membuka kelompok", async ({page, browser}) => {
  test.setTimeout(240000);
  const headers = {Origin: "http://127.0.0.1:5174"};
  const login = await page.request.post("/v1/auth/login", {headers, timeout: 60000, data: {identifier: "alfin-admin", password: initial}});
  expect(login.status()).toBe(200);
  expect((await page.request.post("/v1/auth/change-password", {headers, timeout: 60000, data: {current_password: initial, new_password: updated}})).status()).toBe(200);
  expect((await page.request.post("/v1/auth/login", {headers, timeout: 60000, data: {identifier: "alfin-admin", password: updated}})).status()).toBe(200);
  await page.goto("/app/v2/overview");
  const sidebar = page.locator(".v2-sidebar");
  const ai = sidebar.getByRole("button", {name: "AI intelligence", exact: true});
  await expect(ai).toHaveAttribute("aria-expanded", "false");
  await expect(ai.locator("svg.lucide-chevron-down")).toHaveCount(0);
  await ai.hover();
  await expect(ai).toHaveAttribute("aria-expanded", "true");
  await expect(sidebar.getByRole("button", {name: "AI Assistant", exact: true})).toBeVisible();
  await expect(sidebar.getByRole("button", {name: "AI Insights", exact: true})).toBeVisible();
  await page.screenshot({path: "../.local/rc-evidence/sidebar-desktop.png"});
  await sidebar.getByRole("button", {name: "AI Assistant", exact: true}).click();
  await expect(page).toHaveURL(/\/app\/v2\/assistant/);
  await page.mouse.move(500, 15);
  await expect(ai).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("Tab");
  await ai.focus();
  await expect(ai).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Escape");
  await expect(ai).toHaveAttribute("aria-expanded", "false");
  const mobile = await browser.newContext({baseURL: "http://127.0.0.1:5174", viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true});
  const touch = await mobile.newPage();
  expect((await touch.request.post("/v1/auth/login", {headers, timeout: 60000, data: {identifier: "alfin-admin", password: updated}})).status()).toBe(200);
  await touch.goto("/app/v2/overview");
  await touch.getByRole("button", {name: "Buka navigasi"}).tap();
  const mobileSidebar = touch.locator(".v2-sidebar.open");
  const mobileAI = mobileSidebar.getByRole("button", {name: "AI intelligence", exact: true});
  await mobileAI.tap();
  await expect(mobileAI).toHaveAttribute("aria-expanded", "true");
  await touch.screenshot({path: "../.local/rc-evidence/sidebar-mobile.png"});
  await mobileSidebar.getByRole("button", {name: "AI Assistant", exact: true}).tap();
  await expect(touch).toHaveURL(/\/app\/v2\/assistant/);
  await mobile.close();
});
