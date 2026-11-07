/** Loads every page of a `{ data, count }` list endpoint. */
export async function fetchAllPages<T>(
  fetchPage: (skip: number) => Promise<{ data: T[]; count: number }>,
): Promise<T[]> {
  const records: T[] = []
  let count = 0
  do {
    const page = await fetchPage(records.length)
    if (!page.data.length) break
    records.push(...page.data)
    count = page.count
  } while (records.length < count)
  return records
}
