import { internalIdOf } from "./data";
import styles from "./SubjectName.module.css";

export function internalIdTitle(subject) {
  const internal = internalIdOf(subject);
  return internal ? `Internal ID: ${internal}` : undefined;
}

// A subject; one with a published identifier shows its internal one on hover, e.g. "Internal ID: I58" for Hb0
export default function SubjectName({ subject }) {
  const title = internalIdTitle(subject);
  return (
    <span className={title ? styles.hasInternalId : undefined} title={title}>
      {subject}
    </span>
  );
}
