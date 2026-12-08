# UPI Spend Copilot: Features and Database Fields

Suggested store: PostgreSQL (money as `NUMERIC(14,2)` in paise-safe form, `TIMESTAMPTZ` for times, UUID primary keys). Every user-owned table carries `user_id` and should be protected with row-level security.

## 1. Features by UI area

| UI area | Features | Tables used |
|---|---|---|
| Login / Register | Email + password signup, login, logout, MFA, session/refresh tokens, lockout after failed attempts | users, sessions, audit_logs |
| Profile | Name, address, monthly income, savings goal, alert threshold, per-category budget limits | user_profiles, budgets |
| Transactions summary | Totals (count, debit, credit, net), daily/weekly/monthly summaries, spend by category, budget utilisation | transactions, budgets, summaries |
| Import statement | Upload CSV/PDF/Excel, parse, dedupe, categorise, independent per-import analysis, user approval, store | statement_imports, transactions, import_insights |
| Transaction table | Search, filter, sort, paginate, edit category, delete, review flags | transactions, categories |
| AI Copilot | Natural-language Q&A, agent trace, proposed changes needing approval, chat memory | copilot_sessions, copilot_messages, agent_runs, agent_steps, proposals |
| Subscriptions / bills | Auto-detected recurring payments, manual bills, due dates, reminders, mark as paid | recurring_items, reminders, notifications |
| Cross-cutting | Anomaly and duplicate detection, merchant learning, budget alerts, audit trail | anomalies, merchant_rules, alerts, audit_logs |

## 2. Tables and fields

### users
`id`, `email` (unique), `password_hash` (argon2/bcrypt), `mfa_secret_enc`, `mfa_enabled`, `status`, `failed_login_count`, `locked_until`, `last_login_at`, `created_at`

### sessions
`id`, `user_id`, `refresh_token_hash`, `ip`, `user_agent`, `expires_at`, `revoked_at`, `created_at`

### user_profiles
`user_id` (PK), `full_name`, `phone_enc`, `address_line`, `city`, `state`, `pincode`, `monthly_income`, `savings_goal`, `alert_threshold_pct`, `currency` (default INR), `timezone`, `updated_at`

### accounts
`id`, `user_id`, `display_name`, `institution`, `account_type` (savings, credit_card, wallet, upi), `last4`, `source` (manual_import, aggregator), `aa_consent_id` (nullable), `created_at`
Never store full account numbers, PINs, passwords or UPI PINs.

### statement_imports
`id`, `user_id`, `account_id`, `file_name`, `file_hash` (SHA-256, blocks re-import), `file_type`, `storage_key`, `status` (uploaded, parsed, analysed, approved, failed, discarded), `period_start`, `period_end`, `rows_total`, `rows_added`, `rows_duplicate`, `rows_needs_review`, `error_message`, `created_at`, `approved_at`

### import_insights
`id`, `import_id`, `total_debit`, `total_credit`, `top_categories` (JSON), `unusual_count`, `recurring_count`, `summary_text`, `created_at`

### transactions
`id`, `user_id`, `account_id`, `import_id` (nullable), `txn_date`, `posted_at`, `amount`, `direction` (debit/credit), `currency`, `raw_description`, `merchant_name`, `merchant_id`, `upi_ref` (UTR), `payer_vpa_enc`, `payee_vpa_enc`, `category_id`, `category_source` (rule, model, user, agent), `category_confidence`, `status` (ok, needs_review, duplicate), `duplicate_of_id`, `dedupe_hash` (unique per user), `is_recurring`, `recurring_item_id`, `is_anomaly`, `notes`, `created_at`, `updated_at`, `deleted_at`

### categories
`id`, `user_id` (null for system defaults), `name`, `parent_id`, `kind` (expense/income), `icon`, `color`
Defaults: Food, Travel, Shopping, Entertainment, Bills, Health, Income, Other.

### merchants and merchant_rules
`merchants`: `id`, `canonical_name`, `default_category_id`, `logo_url`
`merchant_rules`: `id`, `user_id`, `pattern`, `match_type` (contains, regex), `category_id`, `created_by` (user/agent), `hit_count`
Rules are written when a user corrects a category, so the Categorisation agent improves over time.

### budgets
`id`, `user_id`, `category_id`, `period` (monthly), `limit_amount`, `effective_from`, `effective_to`, `source` (user, suggested), `created_at`

### budget_snapshots
`id`, `user_id`, `category_id`, `month`, `limit_amount`, `spent_amount`, `utilisation_pct`, `computed_at`

### summaries
`id`, `user_id`, `period_type` (daily, weekly, monthly), `period_start`, `total_debit`, `total_credit`, `by_category` (JSON), `narrative`, `generated_by_run_id`, `created_at`

### recurring_items (subscriptions and bills)
`id`, `user_id`, `name`, `kind` (subscription, bill, emi), `amount`, `cycle` (weekly, monthly, yearly), `next_due_date`, `last_paid_date`, `category_id`, `merchant_id`, `auto_detected`, `detection_confidence`, `status` (active, paused, cancelled), `created_at`

### reminders and notifications
`reminders`: `id`, `user_id`, `recurring_item_id`, `remind_at`, `channel` (in_app, email, sms, push), `status` (scheduled, sent, failed, dismissed), `attempts`, `last_error`, `verified_at`
`notifications`: `id`, `user_id`, `type` (budget_alert, bill_due, anomaly, import_done), `title`, `body`, `read_at`, `created_at`

### anomalies and alerts
`anomalies`: `id`, `user_id`, `transaction_id`, `type` (large_amount, new_merchant, duplicate, burst), `score`, `reason`, `status` (open, confirmed, dismissed)
`alerts`: `id`, `user_id`, `budget_id`, `threshold_pct`, `triggered_at`, `notification_id`

### Copilot and agent orchestration
`copilot_sessions`: `id`, `user_id`, `title`, `created_at`
`copilot_messages`: `id`, `session_id`, `role` (user, assistant), `content`, `run_id`, `created_at`
`agent_runs`: `id`, `user_id`, `session_id`, `trigger` (chat, import, schedule), `intent`, `status`, `started_at`, `finished_at`
`agent_steps`: `id`, `run_id`, `seq`, `phase` (observe, analyse, plan, execute, verify, update), `agent` (orchestrator, processing, categorisation, analysis, budgeting, reminders), `tool_name`, `input` (JSON), `output` (JSON), `status`, `error`, `latency_ms`
`proposals`: `id`, `run_id`, `user_id`, `type` (recategorize, set_budget, create_reminder, delete_txn), `payload` (JSON), `status` (pending, approved, rejected, expired, applied), `decided_at`, `applied_at`, `verified` (bool)
`user_memory`: `id`, `user_id`, `key`, `value` (JSON), `source_run_id`, `updated_at` (spending habits, goals, preferences used as historical context)

### audit_logs
`id`, `user_id`, `actor` (user, agent, system), `action`, `entity_type`, `entity_id`, `before` (JSON), `after` (JSON), `ip`, `created_at`
Append-only. Every agent write references an approved proposal.

## 3. Security-related fields and rules
- Hash passwords with argon2; encrypt phone, VPAs and MFA secrets at the application level with a KMS-managed key.
- Soft delete (`deleted_at`) plus audit log for financial records.
- `dedupe_hash` = hash(user_id, date, amount, direction, normalised merchant, upi_ref) with a unique index.
- Idempotency: `file_hash` on imports and a request idempotency key on write APIs.
- No payment tables. The system only stores reminders, so no payment can be initiated.
- Row-level security on `user_id`, least-privilege DB roles, TLS everywhere, WAF in front of the API, rate limiting on auth and copilot endpoints.

## 4. Aggregator note
If you later use an Account Aggregator, add `consents` (`id`, `user_id`, `aa_consent_handle`, `status`, `fi_types`, `valid_from`, `valid_to`, `revoked_at`) and `aggregator_sync_runs` (`id`, `account_id`, `status`, `fetched_count`, `error`, `started_at`). The `accounts.source` field then distinguishes fetched data from uploaded statements, and failed syncs can fall back to manual import.

## 5. Goals and savings plans
`goals`: `id`, `user_id`, `name`, `goal_type` (bike, mobile, laptop, trip, emergency, other), `target_amount`, `saved_amount`, `target_date`, `status` (active, reached, paused, cancelled), `created_at`, `updated_at`
`goal_contributions`: `id`, `goal_id`, `amount`, `contributed_on`, `note` (user-recorded savings, not payments)
`goal_plans`: `id`, `user_id`, `computed_at`, `monthly_income`, `typical_spend`, `surplus`, `required_monthly`, `gap`, `suggested_cuts` (JSON: category, current, cut, new_limit), `earliest_date`, `run_id`
Plans are estimates from past spending and must be shown as such. Applying cuts to budgets is a user-approved proposal.

## 6. Coupons
`coupon_offers` (catalogue): `id`, `partner_id`, `title`, `offer_text`, `trigger_type` (goal_reached, badge, level_up), `trigger_key` (goal type or badge id), `valid_days`, `stock`, `terms`, `active`
`partners`: `id`, `name`, `logo_url`, `redeem_url`, `status`
`user_coupons`: `id`, `user_id`, `offer_id`, `source` (unique per user, e.g. `goal:<id>`, `badge:<id>`), `code` (unique, issued by the partner or generated), `status` (new, revealed, used, expired), `issued_at`, `revealed_at`, `used_at`, `expires_at`
`badges_earned`: `user_id`, `badge_id`, `earned_at`
Rules: the unique `source` per user prevents issuing the same reward twice. Redemption happens on the partner's side. Never store payment or banking details.
