import { setUpSignIn } from "./account";
import { buy } from "./checkout";
import { showWalks } from "./walks";

const town = new URLSearchParams(window.location.search).get("town") ?? "Tours";
const list = document.querySelector<HTMLElement>("#walks")!;

showWalks(town, list);
setUpSignIn();

document.querySelector<HTMLFormElement>("#buy")!.addEventListener("submit", (event) => {
  event.preventDefault();
  const form = new FormData(event.target as HTMLFormElement);
  buy(String(form.get("walk")), String(form.get("email")));
});
