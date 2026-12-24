/** Runs once when the server starts: a wrong setting stops it now and not at the first visitor. */
export async function register(): Promise<void> {
  if (process.env.NEXT_RUNTIME !== "nodejs") return;
  const { settings } = await import("@/server/settings");
  const { SHOP_NAME, HUB_URL } = settings();
  const { version } = await import("../package.json");
  console.info(`the website of «${SHOP_NAME}» ${version} is starting, its hub is ${HUB_URL}`);
}
