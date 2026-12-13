type Props = {
  pageLabel: string
}

export const SYNTHETIC_DATA_NOTICE =
  'SYNTHETIC / DEMO DATA — Operational records shown here are generated for development and evaluation. They do not represent actual live orders, delivery partners or customer activity.'

export default function DataProvenanceNotice({ pageLabel }: Props) {
  return (
    <aside className="data-provenance-notice" aria-label={`${pageLabel} synthetic data notice`}>
      <strong>SYNTHETIC / DEMO DATA</strong>
      <span>
        {' '}— Operational records shown here are generated for development and evaluation.
        {' '}They do not represent actual live orders, delivery partners or customer activity.
      </span>
      <small>Source-data freshness is unavailable.</small>
    </aside>
  )
}
