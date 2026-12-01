# Set up optional Answer mode

Set `PRODUCTBRAIN_OPENAI_API_KEY` and `PRODUCTBRAIN_OPENAI_MODEL` in the environment of the ProductBrain server. Use your local secret manager or shell to supply the key privately. Restart ProductBrain after updating its environment. Settings shows whether both values are present. The status check does not contact the provider or validate the credentials.

A request needs explicit consent to send its question, selected excerpts and up to three earlier questions in that conversation. The provider can synthesize across sources. Each claim includes exact support quotes tied to immutable versions. The service rejects unresolved citations and detectable inconsistencies, labels paraphrases and interpretations as requiring review, and offers local Evidence fallback. Evidence mode does not use a provider or require credentials.
