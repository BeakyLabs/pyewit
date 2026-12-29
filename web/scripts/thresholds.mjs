export function assertFull(file, actual, summary) {
  for (const key of ["functions", "branches", "lines", "statements"]) {
    const { total, covered } = actual[key];
    if (
      !Number.isSafeInteger(total) ||
      total < 0 ||
      total !== covered ||
      summary[key].total !== total ||
      summary[key].covered !== covered
    )
      throw new Error(
        file + " incomplete " + key + " " + covered + "/" + total,
      );
  }
  if (!actual.lines.total) throw Error(file + " empty");
}
