import { useId, useRef, useState } from "react";
import clsx from "clsx";
import styles from "./Filters.module.css";

// The filters' toolbar; on narrow screens, collapsed behind a "Filters" button, so that the data shows first
export default function FilterPanel({ count, onClear, className, children }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const toggleRef = useRef(null);

  // "Clear filters" goes away, so keep the focus nearby
  function clear() {
    onClear();
    toggleRef.current.focus();
  }

  return (
    <div className={styles.panel}>
      <div className={styles.panelBar}>
        <button
          type="button"
          ref={toggleRef}
          className={styles.toggle}
          aria-expanded={open}
          aria-controls={id}
          aria-label={count ? `Filters (${count} active)` : undefined}
          onClick={() => setOpen(!open)}>
          <svg className={styles.toggleIcon} viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
            <path
              d="M2 3h12M4.5 8h7M7 13h2"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
            />
          </svg>
          Filters
          {count > 0 && <span className={styles.count}>{count}</span>}
          <svg className={styles.toggleCaret} viewBox="0 0 12 12" width="12" height="12" aria-hidden="true">
            <path
              d="M2.5 4.25 6 7.75l3.5-3.5"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </button>
        {count > 0 && (
          <button type="button" className={styles.clear} onClick={clear}>
            Clear filters
          </button>
        )}
      </div>
      <div id={id} className={clsx(styles.toolbar, className, !open && styles.collapsed)}>
        {children}
      </div>
    </div>
  );
}
