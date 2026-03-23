"use client";

import {
  Card,
  CardContent,
  Chip,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from "@mui/material";

export default function FolderSummaryCard({ jobStatus }) {
  if (!jobStatus || !Array.isArray(jobStatus.file_results) || !jobStatus.file_results.length) {
    return null;
  }

  const fileResults = jobStatus.file_results;

  return (
    <Card
      sx={{
        borderRadius: 4,
        border: "1px solid rgba(17, 36, 61, 0.10)",
        boxShadow: "0 24px 50px rgba(17, 36, 61, 0.08)",
      }}
    >
      <CardContent sx={{ p: { xs: 3, md: 4 } }}>
        <Stack spacing={2.5}>
          <Stack direction="row" justifyContent="space-between" alignItems="center" flexWrap="wrap" gap={1.5}>
            <Typography variant="h5" sx={{ fontWeight: 700, color: "#11243d" }}>
              Folder Processing Summary
            </Typography>
            <Chip
              label={`${jobStatus.successful_files || 0} succeeded, ${jobStatus.failed_files || 0} failed`}
              sx={{ backgroundColor: "#1f6f52", color: "#fff", fontWeight: 600 }}
            />
          </Stack>
          <Typography sx={{ color: "#5f6d7d" }}>
            Input folder: {jobStatus.input_folder}
          </Typography>
          <TableContainer
            sx={{
              border: "1px solid rgba(17, 36, 61, 0.08)",
              borderRadius: 3,
              maxHeight: 520,
            }}
          >
            <Table size="small" stickyHeader>
              <TableHead>
                <TableRow>
                  <TableCell sx={{ fontWeight: 700, backgroundColor: "#eef5f1" }}>PDF</TableCell>
                  <TableCell sx={{ fontWeight: 700, backgroundColor: "#eef5f1" }}>Status</TableCell>
                  <TableCell sx={{ fontWeight: 700, backgroundColor: "#eef5f1" }}>Rows</TableCell>
                  <TableCell sx={{ fontWeight: 700, backgroundColor: "#eef5f1" }}>Excel Path</TableCell>
                  <TableCell sx={{ fontWeight: 700, backgroundColor: "#eef5f1" }}>Processed PDF Path</TableCell>
                  <TableCell sx={{ fontWeight: 700, backgroundColor: "#eef5f1" }}>Error</TableCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {fileResults.map((result, index) => (
                  <TableRow key={`${result.pdf_name}-${index}`} hover>
                    <TableCell sx={{ minWidth: 180 }}>{result.pdf_name}</TableCell>
                    <TableCell sx={{ minWidth: 110 }}>{result.status}</TableCell>
                    <TableCell sx={{ minWidth: 90 }}>{result.rows_extracted || 0}</TableCell>
                    <TableCell sx={{ minWidth: 260 }}>{result.excel_path || ""}</TableCell>
                    <TableCell sx={{ minWidth: 260 }}>{result.processed_pdf_path || ""}</TableCell>
                    <TableCell sx={{ minWidth: 220 }}>{result.error || ""}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableContainer>
        </Stack>
      </CardContent>
    </Card>
  );
}
