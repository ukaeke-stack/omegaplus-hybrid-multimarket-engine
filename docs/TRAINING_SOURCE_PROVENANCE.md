# Training source provenance audit

TRAINING-07 adds a read-only structural audit over the source references already
stored with each materialized feature and label. It measures distinct feature
and label source identifiers, source concentration, provenance-record counts,
and gaps in source IDs, evidence references, licence references, and source
URLs. A caller-supplied policy controls minimum source diversity, maximum
single-source concentration, and whether HTTPS URLs are required.

The audit does not fetch source URLs or validate the identity or accuracy of a
provider. It does not verify legal rights or the scope of a licence. It cannot
prove that providers are independent, that their underlying data are
independent, or that a timestamp reflects publication freshness. Those require
a separately maintained and independently reviewed source registry and
licensing evidence.

A passing result means only that recorded provenance satisfies the supplied
structural policy. It does not authorize model training, evaluation,
forecasting, or production deployment.
