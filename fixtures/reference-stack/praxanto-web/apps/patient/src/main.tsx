import { createRoot } from "react-dom/client";
import { AccountPage } from "./account";
import { BookPage } from "./book";

const page = window.location.pathname.startsWith("/account") ? <AccountPage /> : <BookPage />;

createRoot(document.getElementById("root")!).render(page);
