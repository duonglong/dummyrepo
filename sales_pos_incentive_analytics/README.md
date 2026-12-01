# Sales and POS Incentive Analytics

Read-only dashboards, analysis reports, forecast and plan simulation on top of the
incentive ledger of `sales_and_pos_commission_first_end_to_end_slice`.

- Purpose: show credited sales, margin, incentive cost and liability by state, with the
  basis of every figure named, without writing any pay record.
- Scope: reports are live SQL views; employee-level figures and exports follow the main
  app's groups (administrator, finance/HR reviewer, compensation detail viewer).
- Dependency: `sales_and_pos_commission_first_end_to_end_slice` (groups, ledger, scopes).
