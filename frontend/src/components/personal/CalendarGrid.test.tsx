import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CalendarGrid } from "./CalendarGrid";
import type { CalendarEvent } from "../../types";

const event: CalendarEvent = {
  id: "event-1",
  account_id: "account-1",
  calendar_name: "Trabalho",
  calendar_color: "#38bdf8",
  title: "Revisão semanal",
  location: null,
  starts_at: "2026-07-14T12:00:00-03:00",
  ends_at: "2026-07-14T13:00:00-03:00",
  all_day: false,
  status: "confirmed",
  web_url: null,
};

describe("CalendarGrid", () => {
  it("expõe os eventos do dia e permite selecionar uma data", () => {
    const onSelect = vi.fn();
    render(
      <CalendarGrid
        month={new Date(2026, 6, 1)}
        selectedDate={new Date(2026, 6, 1)}
        events={[event]}
        onSelectDate={onSelect}
      />
    );

    const day = screen.getByRole("gridcell", { name: /14 de julho, 1 evento/i });
    fireEvent.click(day);
    expect(onSelect).toHaveBeenCalledWith(expect.any(Date));
    expect((onSelect.mock.calls[0][0] as Date).getDate()).toBe(14);
  });
});
