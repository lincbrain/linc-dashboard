import { createContext, useContext, useId, useRef, useState } from "react";
import clsx from "clsx";
import styles from "./Filters.module.css";

const ClearContext = createContext(null);

// The filters' toolbar; on narrow screens, collapsed behind a "Filters" button, so that the data shows first
export default function FilterPanel({ count, onClear, className, children }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const toggleRef = useRef(null);
  const toolbarRef = useRef(null);

  // "Clear filters" goes away, so move the focus to the Filters button (on narrow screens) or else the first filter
  function clear() {
    onClear();
    const toggle = toggleRef.current;
    if (toggle.offsetParent) toggle.focus();
    else toolbarRef.current.querySelector("button, select, input")?.focus();
  }

  return (
    <ClearContext.Provider value={{ count, clear }}>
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
          <ClearFilters />
        </div>
        <div id={id} ref={toolbarRef} className={clsx(styles.toolbar, className, !open && styles.collapsed)}>
          {children}
        </div>
      </div>
    </ClearContext.Provider>
  );
}

// Once a filter is set; at the end of the toolbar, and beside the Filters button on narrow screens (where the toolbar's
// is hidden)
export function ClearFilters() {
  const { count, clear } = useContext(ClearContext);
  if (!count) return null;
  return (
    <button type="button" className={styles.clear} onClick={clear}>
      Clear filters
    </button>
  );
}
