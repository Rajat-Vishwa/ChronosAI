import { expect, test } from "@playwright/test";

test("renders Chronos dashboard", async ({ page }) => {
  await page.route(/.*\/career\/profile.*/, async (route) => {
    await route.fulfill({
      json: {
        user: { id: 1, name: "Demo Engineer", email: "demo@chronos.local" },
        scorecard: { years: 1.2, projects: 1, skills: 2, evidence: 3, advanced_skills: 1 },
        projects: [],
        skills: [],
        timeline: [],
        outputs: [],
        evidence: []
      }
    });
  });
  await page.route(/.*\/repos.*/, async (route) => {
    await route.fulfill({
      json: [
        {
          id: 1,
          name: "backend-api",
          full_name: "demo/backend-api",
          description: "FastAPI service",
          private: false,
          fork: false,
          html_url: null,
          default_branch: "main",
          language: "Python",
          stars: 4,
          selected: true,
          pushed_at: null
        }
      ]
    });
  });
  await page.route(/.*\/analysis\/agents.*/, async (route) => {
    await route.fulfill({
      json: [
        {
          name: "repository_agent",
          label: "Repository Agent",
          tier: "heavy",
          prompt_file: "repository_agent.md",
          prompt: "Return JSON only."
        }
      ]
    });
  });
  await page.goto("/");
  await expect(page.getByText("Chronos AI")).toBeVisible();
  await expect(page.getByText("Evidence Career Memory")).toBeVisible();
  await expect(page.getByText("demo/backend-api")).toBeVisible();
  await expect(page.getByText("Repository Agent")).toBeVisible();
});
