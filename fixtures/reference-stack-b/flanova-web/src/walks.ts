import { get, type Walk } from "./api";

/** Lists the walks of a town and plays the ones the visitor has bought. */
export async function showWalks(town: string, list: HTMLElement): Promise<void> {
  const walks = await get<Walk[]>(`/walks?town=${encodeURIComponent(town)}`);
  list.replaceChildren(
    ...walks.map((walk) => {
      const item = document.createElement("li");
      item.textContent = `${walk.title} (${walk.minutes} min)`;
      if (walk.audioUrl) {
        const player = document.createElement("audio");
        player.controls = true;
        player.src = walk.audioUrl;
        item.append(player);
      }
      return item;
    }),
  );
}
