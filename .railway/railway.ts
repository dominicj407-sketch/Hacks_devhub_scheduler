import { defineRailway, github, project, service } from "railway/iac";
// This repository manages only its own resources in the environment. Other
// repositories export their own partial name.
// See https://docs.railway.com/infrastructure-as-code#multi-repo-projects
export const partial = "Hacks_devhub_scheduler";
export default defineRailway(() => {
  const Hacks_devhub_scheduler = service("Hacks_devhub_scheduler", {
    // cronSchedule from CaC: "0 8 * * *"
    source: github("dominicj407-sketch/Hacks_devhub_scheduler", { branch: "codex/upgrade-hackathon-scraper", checkSuites: false }),
    build: { buildEnvironment: "V3", builder: "DOCKERFILE", dockerfilePath: "Dockerfile" },
    start: "python main.py",
    deploy: { cronSchedule: "0 8 * * *", restartPolicyType: "NEVER", sleepApplication: false },
    replicas: { "sfo": 1 },
    networking: { privateNetworkEndpoint: "hacksdevhubscheduler" },
  });

  return project("believable-wonder", {
    variables: { managed: false },
    resources: [Hacks_devhub_scheduler],
  });
});
