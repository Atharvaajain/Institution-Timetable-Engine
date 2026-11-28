import { render, screen } from "@testing-library/react";
import TimetableGrid, { type Entry } from "./TimetableGrid";

const entry = (id: string, weekday: number, start: number, end: number, extra: Partial<Entry> = {}): Entry => ({
  id, course: id, course_code: id.toUpperCase(), course_name: `Course ${id}`, kind: "LECTURE", label: id, elective_group: null,
  room: "r1", room_code: "LH-1", weekday, start_min: start, end_min: end, is_locked: false,
  batches: [{ id: "b", name: "CSE-A" }], faculty: [{ id: "f", name: "Dr. Rao" }], ...extra,
});

test("places classes in their rows by clock time and stacks overlaps in separate lanes", () => {
  const rows = [{ key: "1", label: "Mon" }, { key: "2", label: "Tue" }];
  // 09:00-09:50 and 09:30-10:20 come from unaligned shifts and overlap in minutes.
  const entries = [entry("a", 1, 540, 590), entry("b", 1, 570, 620), entry("c", 2, 540, 590, { status: "CANCELLED" })];
  render(<TimetableGrid rows={rows} entries={entries} rowOf={(e) => String(e.weekday)} meta={(e) => e.room_code ?? ""} />);
  const a = screen.getByText("A").closest("button")!;
  const b = screen.getByText("B").closest("button")!;
  expect(a.style.top).not.toEqual(b.style.top); // overlapping -> different lanes
  expect(parseFloat(b.style.left)).toBeGreaterThan(parseFloat(a.style.left));
  expect(screen.getByText("C").closest("button")!.className).toContain("line-through");
  expect(a).not.toHaveAttribute("aria-disabled"); // read-only cards stay clickable
});
