import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { ResourceForm, type ResourceConfig } from "./ResourcePage";

vi.mock("../lib/term", () => ({ useTerm: () => ({ term: undefined, terms: [] }) }));

const config: ResourceConfig = {
  title: "Rooms", path: "/rooms/",
  fields: [{ name: "code", label: "Code", required: true }, { name: "building", label: "Building" },
    { name: "capacity", label: "Capacity", type: "number" }, { name: "department", label: "Department", type: "select", options: [] }],
  columns: [],
};

test("editing keeps empty text as an empty string and sends empty choices/numbers as null", async () => {
  const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ id: "r1" }), { status: 200, headers: { "Content-Type": "application/json" } }));
  globalThis.fetch = fetchMock;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <ResourceForm config={config} initial={{ id: "r1", code: "LH-1", building: "", capacity: "", department: "" }} onSaved={() => {}} onCancel={() => {}} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(fetchMock).toHaveBeenCalled());
  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toBe("/api/v1/rooms/r1/");
  expect(init.method).toBe("PATCH");
  expect(JSON.parse(init.body)).toEqual({ code: "LH-1", building: "", capacity: null, department: null });
});
