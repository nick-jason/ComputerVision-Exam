import { useEffect, useState } from "react";

/** Row selection plus single and bulk delete for one table. */
export function useRowDeletion({
  ids,
  noun,
  deleteRow,
  onDeleted,
}: {
  /** Ids that currently exist; selections outside this list are dropped. */
  ids: string[];
  /** Plural, for the error message: "events". */
  noun: string;
  deleteRow: (id: string) => Promise<void>;
  onDeleted: (ids: Set<string>) => void;
}) {
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Drop selections for rows that disappeared (deleted elsewhere / polling).
  const idKey = ids.join("|");
  useEffect(() => {
    setSelected((prev) => {
      if (prev.size === 0) return prev;
      const alive = new Set(ids);
      const next = new Set([...prev].filter((id) => alive.has(id)));
      return next.size === prev.size ? prev : next;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idKey]);

  async function remove(targets: string[]): Promise<void> {
    setDeleting(true);
    const deleted = new Set<string>();
    const failures: unknown[] = [];
    // No bulk endpoint: delete a few at a time so a big selection doesn't flood the server.
    for (let i = 0; i < targets.length; i += 5) {
      const batch = targets.slice(i, i + 5);
      const results = await Promise.allSettled(batch.map((id) => deleteRow(id)));
      results.forEach((r, j) => (r.status === "fulfilled" ? deleted.add(batch[j]) : failures.push(r.reason)));
    }
    onDeleted(deleted);
    setSelected((prev) => new Set([...prev].filter((id) => !deleted.has(id))));
    const [first] = failures;
    setError(
      failures.length === 0
        ? null
        : targets.length === 1 && first instanceof Error
          ? first.message
          : `Could not delete ${failures.length} of ${targets.length} selected ${noun}.`,
    );
    setDeleting(false);
  }

  return { selected, setSelected, deleting, error, remove };
}
