import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "./App";
import { AuthProvider } from "./lib/auth";

test("unauthenticated users see the sign-in form", async () => {
  globalThis.fetch = vi.fn().mockResolvedValue(new Response(null, { status: 401 }));
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={["/"]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
});

test("login errors from the API are shown to the user", async () => {
  const { fireEvent } = await import("@testing-library/react");
  globalThis.fetch = vi.fn().mockImplementation((url: string) =>
    Promise.resolve(url.includes("login")
      ? new Response(JSON.stringify({ detail: "Invalid email or password." }), { status: 401, headers: { "Content-Type": "application/json" } })
      : new Response(null, { status: 401 })));
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={["/login"]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "a@b.edu" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong-pass" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");
});
