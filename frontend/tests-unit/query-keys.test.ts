import { expect, test } from "bun:test"
import { QueryClient } from "@tanstack/react-query"
import {
  appsReadApplicationsQueryKey,
  appsReadJobsQueryKey,
  oidcReadPublicInfoQueryKey,
} from "@/client/@tanstack/react-query.gen"
import { allOf } from "@/lib/queryKeys"

test("allOf matches all params of one operation only", async () => {
  const qc = new QueryClient()
  qc.setQueryData(
    appsReadJobsQueryKey({
      path: { app_id: "a" },
      query: { skip: 0, limit: 200 },
    }),
    1,
  )
  qc.setQueryData(appsReadJobsQueryKey({ path: { app_id: "b" } }), 2)
  qc.setQueryData(
    appsReadApplicationsQueryKey({ query: { skip: 20, limit: 20 } }),
    3,
  )
  expect(
    qc.getQueryCache().findAll({ queryKey: allOf(appsReadJobsQueryKey) })
      .length,
  ).toBe(2)
  expect(
    qc
      .getQueryCache()
      .findAll({ queryKey: allOf(appsReadApplicationsQueryKey) }).length,
  ).toBe(1)
})

test("allOf ignores a baseURL override", () => {
  const qc = new QueryClient()
  qc.setQueryData(
    oidcReadPublicInfoQueryKey({ baseURL: "https://example.test" }),
    1,
  )
  expect(
    qc.getQueryCache().findAll({ queryKey: allOf(oidcReadPublicInfoQueryKey) })
      .length,
  ).toBe(1)
})
