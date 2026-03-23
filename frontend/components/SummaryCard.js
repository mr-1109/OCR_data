"use client";

import {
  Card,
  CardContent,
  Chip,
  Divider,
  Box,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from "@mui/material";

const metricStyles = {
  borderRadius: 3,
  padding: 2,
  minWidth: 140,
  background: "rgba(17, 36, 61, 0.04)",
  border: "1px solid rgba(17, 36, 61, 0.08)",
};

const PREVIEW_COLUMNS = [
  "SOURCE_PAGE",
  "VOTER_ID",
  "IDCARD_NO",
  "VNAME",
  "FNAME",
  "HNO",
  "AGE",
  "SEX",
  "AC_NO",
  "SECTION_NO",
  "PART_NO",
  "AREACOLONY",
  "RELATION",
  "RELATION_TYPE",
];

export default function SummaryCard({ summary }) {
  if (!summary) {
    return null;
  }

  const allRows = summary.extracted_rows || [];

  return (
    <Card
      sx={{
        borderRadius: 4,
        border: "1px solid rgba(17, 36, 61, 0.10)",
        boxShadow: "0 24px 50px rgba(17, 36, 61, 0.08)",
      }}
    >
      <CardContent sx={{ p: { xs: 3, md: 4 } }}>
        <Stack spacing={3}>
          <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1.5}>
            <Typography variant="h5" sx={{ fontWeight: 700, color: "#11243d" }}>
              Extraction Summary
            </Typography>
            <Chip
              label={`${summary.extracted_rows?.length || 0} rows ready`}
              sx={{ backgroundColor: "#11243d", color: "#fff", fontWeight: 600 }}
            />
          </Stack>

          <Stack direction={{ xs: "column", md: "row" }} spacing={2}>
            <Metric title="Total Pages" value={summary.total_pages} />
            <Metric title="Matched Pages" value={summary.matched_pages} />
            <Metric title="Skipped Pages" value={summary.skipped_pages} />
            <Metric title="Extracted Rows" value={summary.extracted_rows?.length || 0} />
          </Stack>

          <Divider />

          <Stack spacing={1.5}>
            <Typography variant="h6" sx={{ fontWeight: 700, color: "#11243d" }}>
              Page Debug
            </Typography>
            <TableContainer>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Page</TableCell>
                    <TableCell>Matched</TableCell>
                    <TableCell>Score</TableCell>
                    <TableCell>Rows</TableCell>
                    <TableCell>Reasons</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {(summary.page_debug_info || []).map((page) => (
                    <TableRow key={page.page_number}>
                      <TableCell>{page.page_number}</TableCell>
                      <TableCell>{page.matched ? "Yes" : "No"}</TableCell>
                      <TableCell>{page.score}</TableCell>
                      <TableCell>{page.rows_extracted}</TableCell>
                      <TableCell>{(page.reasons || []).join(", ")}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          </Stack>

          <Divider />

          <Stack spacing={1.5}>
            <Stack
              direction="row"
              justifyContent="space-between"
              alignItems="center"
              flexWrap="wrap"
              gap={1}
            >
              <Typography variant="h6" sx={{ fontWeight: 700, color: "#11243d" }}>
                Extracted Values Table
              </Typography>
              <Typography sx={{ color: "#5f6d7d", fontSize: 14 }}>
                Showing all {allRows.length} extracted row{allRows.length === 1 ? "" : "s"}
              </Typography>
            </Stack>
            {allRows.length ? (
              <TableContainer
                sx={{
                  border: "1px solid rgba(17, 36, 61, 0.08)",
                  borderRadius: 3,
                  maxHeight: 560,
                }}
              >
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      {PREVIEW_COLUMNS.map((column) => (
                        <TableCell
                          key={column}
                          sx={{
                            fontWeight: 700,
                            whiteSpace: "nowrap",
                            backgroundColor: "#f3efe7",
                          }}
                        >
                          {column}
                        </TableCell>
                      ))}
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {allRows.map((row, index) => (
                      <TableRow key={`${row.IDCARD_NO || "row"}-${index}`} hover>
                        {PREVIEW_COLUMNS.map((column) => (
                          <TableCell
                            key={`${column}-${index}`}
                            sx={{
                              minWidth:
                                column === "AREACOLONY" || column === "VNAME" || column === "FNAME" || column === "RELATION"
                                  ? 180
                                  : column === "SOURCE_PAGE"
                                    ? 100
                                    : 110,
                              verticalAlign: "top",
                            }}
                          >
                            {row[column] || ""}
                          </TableCell>
                        ))}
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableContainer>
            ) : (
              <Box
                sx={{
                  borderRadius: 3,
                  border: "1px dashed rgba(17, 36, 61, 0.16)",
                  backgroundColor: "rgba(17, 36, 61, 0.03)",
                  px: 2,
                  py: 3,
                }}
              >
                <Typography sx={{ color: "#5f6d7d" }}>
                  No rows were extracted, so there is no Excel preview to show.
                </Typography>
              </Box>
            )}
          </Stack>
        </Stack>
      </CardContent>
    </Card>
  );
}

function Metric({ title, value }) {
  return (
    <Stack sx={metricStyles}>
      <Typography sx={{ color: "#5f6d7d", fontSize: 13, textTransform: "uppercase", letterSpacing: 1 }}>
        {title}
      </Typography>
      <Typography sx={{ color: "#11243d", fontSize: 30, fontWeight: 700 }}>{value}</Typography>
    </Stack>
  );
}
