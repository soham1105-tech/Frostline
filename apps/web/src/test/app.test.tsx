import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import App from "@/App";

describe("FROSTLINE Command Foundation Shell", () => {
  it("renders brand identity, operational region, and authentication gate", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/health")) {
          return new Response(
            JSON.stringify({
              status: "ok",
              service: "frostline-api",
              environment: "test",
              operational_district: {
                code: "IN-HP-LS",
                name: "Lahaul-Spiti",
                headquarters: "Keylong",
                region_code: "IN-HP",
                region: "Himachal Pradesh",
                provenance: "verified",
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.endsWith("/ready")) {
          return new Response(
            JSON.stringify({
              status: "ready",
              checks: {
                database: { status: "ok" },
                postgis: { status: "ok", version: "3.4 USE_GEOS=1" },
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(JSON.stringify({ error: { code: "not_found", message: "Not found" } }), {
          status: 404,
        });
      })
    );

    render(<App />);

    expect(screen.getByText("FROSTLINE")).toBeInTheDocument();
    expect((await screen.findAllByText(/Lahaul-Spiti/i)).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("combobox", { name: /language/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign in/i })).toBeInTheDocument();

    // Switching to Create Account reveals the Account Type dropdown (Citizen / Responder / Commander)
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));
    const roleSelect = screen.getByRole("combobox", { name: /account type/i });
    expect(roleSelect).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Citizen/i })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Responder/i })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Commander/i })).toBeInTheDocument();

    vi.unstubAllGlobals();
  });
});
