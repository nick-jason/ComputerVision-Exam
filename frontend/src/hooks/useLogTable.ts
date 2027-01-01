import { useMemo, useState } from "react";
import { behaviorLabel } from "../lib/behaviors";
import { TIME_FILTER_ALL, inTimeRange, timeBounds, type TimeFilterValue, type TimeSort } from "../lib/timeFilter";

const PAGE_SIZE = 25;

/** How to read a row. Define it once outside the component so it keeps its identity. */
export interface LogTableColumns<T> {
  timeOf: (row: T) => string;
  /** Behavior filter values the row matches; a row can have several. */
  behaviorsOf: (row: T) => string[];
  /** Menu text for a filter value. Defaults to the behavior's name. */
  labelOf?: (behavior: string) => string;
}

/** Time range, sort order, behavior filter and paging shared by the Event Log tables. */
export function useLogTable<T>(rows: T[], { timeOf, behaviorsOf, labelOf = behaviorLabel }: LogTableColumns<T>) {
  const [behavior, setBehavior] = useState("all");
  const [time, setTime] = useState<TimeFilterValue>(TIME_FILTER_ALL);
  const [sort, setSort] = useState<TimeSort>("newest");
  const [page, setPage] = useState(1);

  const options = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const row of rows) for (const b of behaviorsOf(row)) counts[b] = (counts[b] ?? 0) + 1;
    return Object.keys(counts)
      .sort()
      .map((b) => ({ value: b, label: labelOf(b), count: counts[b] }));
  }, [rows, behaviorsOf, labelOf]);
  const behaviorRows = useMemo(
    () => (behavior === "all" ? rows : rows.filter((row) => behaviorsOf(row).includes(behavior))),
    [rows, behavior, behaviorsOf],
  );
  // The log refreshes every few seconds, so relative ranges ("last hour") stay current.
  const filtered = useMemo(() => {
    const bounds = timeBounds(time, Date.now());
    const ms = (row: T) => new Date(timeOf(row)).getTime() || 0;
    return behaviorRows
      .filter((row) => inTimeRange(timeOf(row), bounds))
      .sort((a, b) => (sort === "newest" ? ms(b) - ms(a) : ms(a) - ms(b)));
  }, [behaviorRows, time, sort, timeOf]);

  const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount); // deletes can shrink the list under us

  /** Any filter or sort change starts again from the first page. */
  function reset<V>(set: (value: V) => void) {
    return (value: V) => {
      set(value);
      setPage(1);
    };
  }

  return {
    /** Rows on the current page. */
    visible: filtered.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE),
    timeFilter: {
      value: time,
      onChange: reset(setTime),
      sort,
      onSortChange: reset(setSort),
      timestamps: behaviorRows.map(timeOf),
    },
    behaviorFilter: { allCount: rows.length, value: behavior, options, onChange: reset(setBehavior) },
    pagination: { page: currentPage, pageSize: PAGE_SIZE, total: filtered.length, onPage: setPage },
    clearFilters: () => {
      setBehavior("all");
      setTime(TIME_FILTER_ALL);
      setPage(1);
    },
  };
}
