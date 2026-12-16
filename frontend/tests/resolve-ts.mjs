// Test-only Node module hook: lets `node --test` load the app's .ts files,
// whose relative imports have no extension (Next.js resolves those itself).
export async function resolve(specifier, context, nextResolve) {
  try {
    return await nextResolve(specifier, context);
  } catch (error) {
    if (error?.code === "ERR_MODULE_NOT_FOUND" && specifier.startsWith(".")) {
      return nextResolve(`${specifier}.ts`, context);
    }
    throw error;
  }
}
