// Matomo Cloud counts page views on the patient site. This is the tracker Matomo gives a Cloud
// account: the script comes from Matomo's CDN, and the hits go to the account's own address.
const MATOMO = "https://praxanto.matomo.cloud/";

type Queue = unknown[][];

export function startAnalytics(siteId: string): void {
  const w = window as unknown as { _paq?: Queue };
  const queue = (w._paq = w._paq || []);
  queue.push(["setTrackerUrl", MATOMO + "matomo.php"]);
  queue.push(["setSiteId", siteId]);
  queue.push(["trackPageView"]);
  queue.push(["enableLinkTracking"]);

  const script = document.createElement("script");
  script.async = true;
  script.src = "https://cdn.matomo.cloud/praxanto.matomo.cloud/matomo.js";
  document.head.appendChild(script);
}
