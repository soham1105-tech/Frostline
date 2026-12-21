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

  it("switches cleanly to 6-digit email verification screen when Cognito OTP is enabled", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/auth/config")) {
          return new Response(
            JSON.stringify({ cognito_enabled: true, email_verification_required: true }),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.endsWith("/auth/cognito/register")) {
          return new Response(
            JSON.stringify({
              email: "judge@example.com",
              email_verification_required: true,
              message: "We sent a 6-digit verification code to your email.",
            }),
            { status: 201, headers: { "Content-Type": "application/json" } }
          );
        }
        return new Response(JSON.stringify({ status: "ok" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      })
    );

    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));
    expect(
      await screen.findByText(/We'll send a 6-digit code to verify your email/i)
    ).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/full name/i), { target: { value: "Test Judge" } });
    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: "judge@example.com" },
    });
    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "WinterSafePass!2026" },
    });
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));

    expect(await screen.findByRole("heading", { name: /Verify Your Email/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/6-Digit Email Code/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Resend verification code/i })).toBeInTheDocument();

    vi.unstubAllGlobals();
  });
});
