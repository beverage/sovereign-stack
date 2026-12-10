import { createRoot } from "react-dom/client";
import { AccountPage } from "./account";
import { startAnalytics } from "./analytics";
import { BookPage } from "./book";

startAnalytics(import.meta.env.VITE_MATOMO_SITE_ID);

const page = window.location.pathname.startsWith("/account") ? <AccountPage /> : <BookPage />;

createRoot(document.getElementById("root")!).render(page);
