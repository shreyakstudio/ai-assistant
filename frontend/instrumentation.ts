// Runs once when the Next.js server starts, before it handles requests.

export async function register() {
  // Settings only exist on the Node.js server
  if (process.env.NEXT_RUNTIME === "nodejs") {
    const { assertServerConfig } = await import("./lib/config");

    try {
      assertServerConfig();
    } catch (error) {
      // The message names the settings, never their values. Exiting
      // (instead of answering every request with an error) makes a
      // misconfigured deployment fail visibly on the hosting platform.
      console.error(error instanceof Error ? error.message : "Invalid server configuration.");
      process.exit(1);
    }
  }
}
