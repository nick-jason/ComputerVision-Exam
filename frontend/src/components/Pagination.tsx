import { Icon } from "./Icon";

/** "Showing x – y of z" plus up to 5 page numbers centred on the current page. */
export function Pagination({
  label,
  page,
  pageSize,
  total,
  onPage,
}: {
  label: string;
  page: number;
  pageSize: number;
  total: number;
  onPage: (page: number) => void;
}) {
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  const windowEnd = Math.min(pageCount, Math.max(1, page - 2) + 4);
  const windowStart = Math.max(1, windowEnd - 4);
  const pages = Array.from({ length: windowEnd - windowStart + 1 }, (_, i) => windowStart + i);

  return (
    <nav className="log-pagination" aria-label={label}>
      <span className="pagination-info">
        Showing {(page - 1) * pageSize + 1} – {Math.min(page * pageSize, total)} of {total}
      </span>
      {pageCount > 1 && (
        <div className="pagination-controls">
          <button
            type="button"
            className="pagination-btn"
            disabled={page <= 1}
            onClick={() => onPage(page - 1)}
            aria-label="Previous page"
          >
            <Icon name="chevronLeft" size={14} />
          </button>
          {pages.map((n) => (
            <button
              key={n}
              type="button"
              className={n === page ? "pagination-btn active" : "pagination-btn"}
              aria-current={n === page ? "page" : undefined}
              onClick={() => onPage(n)}
            >
              {n}
            </button>
          ))}
          <button
            type="button"
            className="pagination-btn"
            disabled={page >= pageCount}
            onClick={() => onPage(page + 1)}
            aria-label="Next page"
          >
            <Icon name="chevronRight" size={14} />
          </button>
        </div>
      )}
    </nav>
  );
}
