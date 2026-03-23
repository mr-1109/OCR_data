"use client";

import CloudUploadOutlinedIcon from "@mui/icons-material/CloudUploadOutlined";
import {
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  Stack,
  Typography,
} from "@mui/material";

export default function UploadCard({
  file,
  loading,
  onFileChange,
  onExtract,
  onDownload,
  canDownload,
}) {
  return (
    <Card
      sx={{
        borderRadius: 4,
        border: "1px solid rgba(34, 44, 61, 0.12)",
        boxShadow: "0 24px 60px rgba(27, 39, 56, 0.10)",
        background:
          "linear-gradient(180deg, rgba(255,255,255,0.95) 0%, rgba(249,246,240,0.98) 100%)",
      }}
    >
      <CardContent sx={{ p: { xs: 3, md: 4 } }}>
        <Stack spacing={3}>
          <Box>
            <Typography variant="h4" sx={{ fontWeight: 700, color: "#11243d", mb: 1 }}>
              Hindi Voter PDF to Excel Extractor
            </Typography>
            <Typography sx={{ color: "#49566a", maxWidth: 760 }}>
              Upload a multi-page Hindi voter-list PDF. The backend classifies every page,
              processes only pages that match the voter-card layout, and exports the
              extracted rows to Excel.
            </Typography>
          </Box>

          <Stack
            direction={{ xs: "column", md: "row" }}
            spacing={2}
            alignItems={{ xs: "stretch", md: "center" }}
          >
            <Button
              component="label"
              variant="contained"
              startIcon={<CloudUploadOutlinedIcon />}
              disabled={loading}
              sx={{
                minWidth: 220,
                borderRadius: 999,
                px: 3,
                py: 1.5,
                backgroundColor: "#b65434",
                "&:hover": { backgroundColor: "#924127" },
              }}
            >
              Upload PDF
              <input
                hidden
                accept="application/pdf"
                type="file"
                disabled={loading}
                onChange={onFileChange}
              />
            </Button>
            <Chip
              label={file ? file.name : "No file selected"}
              sx={{
                maxWidth: "100%",
                justifyContent: "flex-start",
                fontSize: 14,
                height: "auto",
                "& .MuiChip-label": {
                  display: "block",
                  whiteSpace: "normal",
                  paddingY: 1,
                },
              }}
            />
          </Stack>

          <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
            <Button
              variant="contained"
              disabled={!file || loading}
              onClick={onExtract}
              sx={{
                borderRadius: 999,
                px: 3,
                py: 1.35,
                backgroundColor: "#11243d",
                "&:hover": { backgroundColor: "#0a172b" },
              }}
            >
              Extract
            </Button>
            <Button
              variant="outlined"
              disabled={!file || !canDownload || loading}
              onClick={onDownload}
              sx={{
                borderRadius: 999,
                px: 3,
                py: 1.35,
                borderColor: "#11243d",
                color: "#11243d",
              }}
            >
              Download Excel
            </Button>
          </Stack>
        </Stack>
      </CardContent>
    </Card>
  );
}
