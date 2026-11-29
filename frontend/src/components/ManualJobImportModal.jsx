import IntakeSteps from './IntakeSteps';
import { useState } from 'react';
import {
  Accordion,
  Badge,
  Button,
  FileInput,
  Group,
  Modal,
  Select,
  Stack,
  Table,
  Text,
} from '@mantine/core';
import { Download, FileUp, ShieldAlert } from 'lucide-react';
import AppFeedback from './AppFeedback';
import { useRequestMutation } from '../hooks/useRequests';
import { ModalError } from '../hooks/useModal';

const COLUMN_GUIDE = [
  { name: 'company', required: true, format: 'Text, max 200 characters', example: 'Example Systems', meaning: 'Employer name shown for the role.' },
  { name: 'title', required: true, format: 'Text, max 300 characters', example: 'Senior Backend Engineer', meaning: 'Job title from the posting.' },
  { name: 'apply_url', required: true, format: 'Full http(s) URL, max 2,048 characters', example: 'https://jobs.example.com/roles/123', meaning: 'Job posting/application link. Saved as provided; the app does not verify it during import.' },
  { name: 'description', required: true, format: 'Plain text, max 20,000 characters', example: 'Build distributed services…', meaning: 'Role description used later for review and matching.' },
  { name: 'location', required: false, format: 'Text, max 300 characters', example: 'London, United Kingdom', meaning: 'City, region, or remote scope. The selected market applies to every row.' },
  { name: 'legal_employer_name', required: false, format: 'Text, max 200 characters', example: 'Example Systems UK Ltd', meaning: 'Legal employing entity; used with requisition_id for deduplication.' },
  { name: 'requisition_id', required: false, format: 'Text, max 100 characters', example: 'ENG-123', meaning: 'Employer’s unique job reference; used with employer name for deduplication.' },
  { name: 'posted_at', required: false, format: 'YYYY-MM-DD', example: '2026-09-28', meaning: 'Date the job was posted.' },
  { name: 'seniority', required: false, format: 'SDE 1, SDE 2, Senior Engineer, Lead / Staff, Principal, or Unknown', example: 'Senior Engineer', meaning: 'Optional manually supplied band for archive experience sorting. Leave blank if unclear.' },
  { name: 'salary_min', required: false, format: 'Non-negative number', example: '120000', meaning: 'Lower end of the stated salary range.' },
  { name: 'salary_max', required: false, format: 'Non-negative number', example: '150000', meaning: 'Upper end of the stated salary range.' },
  { name: 'salary_currency', required: false, format: 'Three-letter currency code', example: 'GBP', meaning: 'Required with either salary amount; e.g. GBP, EUR, CAD, AUD, or USD.' },
  { name: 'salary_interval', required: false, format: 'ANNUAL, MONTHLY, or HOURLY', example: 'ANNUAL', meaning: 'Required with either salary amount. Do not convert currencies.' },
  { name: 'work_mode', required: false, format: 'Text, max 100 characters', example: 'Hybrid', meaning: 'On-site, hybrid, remote, or the posting’s own wording.' },
  { name: 'source_name', required: false, format: 'Text, max 200 characters', example: 'Company careers page', meaning: 'Where you found the role.' },
  { name: 'source_url', required: false, format: 'Full http(s) URL, max 2,048 characters', example: 'https://careers.example.com', meaning: 'Link to the source page, if different from apply_url.' },
  { name: 'notes', required: false, format: 'Text, max 2,000 characters', example: 'Referral available', meaning: 'Personal context retained with the imported role.' },
  { name: 'sponsorship_notes', required: false, format: 'Text, max 2,000 characters', example: 'Posting says visa sponsorship may be available', meaning: 'Stored as an unverified claim; it does not set the app’s sponsorship status.' },
  { name: 'sponsorship_source_url', required: false, format: 'Full http(s) URL, max 2,048 characters', example: 'https://jobs.example.com/roles/123', meaning: 'Source for the unverified sponsorship note.' },
];
const TEMPLATE_COLUMNS = COLUMN_GUIDE.map(({ name }) => name);

export default function ManualJobImportModal({ opened, onClose, countries, defaultCountry, onImported }) {
  const [countryCode, setCountryCode] = useState(defaultCountry || 'UK');
  const [file, setFile] = useState(null);
  const [csvText, setCsvText] = useState('');
  const [preview, setPreview] = useState(null);
  const { mutate, busy: loading, error, setError } = useRequestMutation();

  const reset = () => {
    setFile(null);
    setCsvText('');
    setPreview(null);
    setError('');
  };

  const close = () => {
    if (loading) return;
    reset();
    onClose();
  };

  const selectFile = async (nextFile) => {
    setFile(nextFile);
    setPreview(null);
    setError('');
    if (!nextFile) {
      setCsvText('');
      return;
    }
    if (nextFile.size > 2_500_000) {
      setCsvText('');
      setError('CSV is too large. Maximum file size is 2.5 MB.');
      return;
    }
    try {
      const bytes = await nextFile.arrayBuffer();
      setCsvText(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
    } catch {
      setCsvText('');
      setError('Could not read this file as UTF-8. Save it as CSV UTF-8 and try again.');
    }
  };

  const requestBody = () => JSON.stringify({ country_code: countryCode, filename: file?.name || 'jobs.csv', csv_text: csvText });

  const previewFile = () => mutate('Could not preview this CSV.', '/api/jobs/import/preview', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: requestBody(),
  }, { onSuccess: setPreview, setError, onError: () => setPreview(null) });

  const importFile = () => {
    if (!preview?.ready_count) return null;
    return mutate('The CSV could not be imported.', '/api/jobs/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: requestBody(),
    }, {
      setError,
      onSuccess: (data) => {
        reset();
        onClose();
        return onImported?.(data);
      },
    });
  };

  const downloadTemplate = () => {
    const blob = new Blob([`${TEMPLATE_COLUMNS.join(',')}\r\n`], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = 'manual-job-import-template.csv';
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const downloadGuide = () => {
    const rows = COLUMN_GUIDE.map((column) => `| \`${column.name}\` | ${column.required ? 'Yes' : 'No'} | ${column.format} | ${column.meaning} Example: ${column.example} |`);
    const contents = [
      '# Manual job CSV import guide',
      '',
      'Save as UTF-8 CSV. Comma and semicolon separators are accepted. Keep the header row and use one job per row. Quote cells with commas or line breaks. Select one market for the entire file; do not add a country column.',
      '',
      'Maximum file size: 2.5 MB. Maximum: 1,000 non-empty job rows. Extra columns are ignored. Duplicate roles are skipped. Invalid rows are reported in preview; valid rows can still be imported.',
      '',
      'Salary amounts require salary_currency and salary_interval when either amount is present. salary_min cannot exceed salary_max.',
      '',
      '| Column | Required | Format | Meaning and example |',
      '| --- | --- | --- | --- |',
      ...rows,
      '',
      'Imported job, link, fit, and sponsorship status remain unverified. sponsorship_notes are saved as unverified claims.',
      '',
    ].join('\n');
    const blob = new Blob([contents], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = 'manual-job-import-guide.md';
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const countryOptions = countries.map((item) => ({ value: item.code, label: item.name }));

  return (
    <Modal opened={opened} onClose={close} title="Upload job CSV" size="xl" centered>
      <Stack gap="md">
        <IntakeSteps source="Choose file" review="Review rows" reviewing={Boolean(preview)} />
        <Text size="sm" c="dimmed">
          One selected market applies to every row. Use one job per row. The downloaded template has the exact headers; open the column guide for formats, limits, and examples.
        </Text>
        <Group align="flex-end" grow wrap="wrap">
          <Select
            label="Market for this file"
            data={countryOptions}
            value={countryCode}
            onChange={(value) => { setCountryCode(value || 'UK'); setPreview(null); }}
            searchable
            allowDeselect={false}
          />
          <Group gap="xs" wrap="wrap">
            <Button variant="default" leftSection={<Download size={15} />} onClick={downloadTemplate}>
              CSV template
            </Button>
            <Button variant="default" leftSection={<Download size={15} />} onClick={downloadGuide}>
              Format guide
            </Button>
          </Group>
        </Group>
        <FileInput
          label="CSV file"
          placeholder="Choose a .csv file"
          accept=".csv,text/csv"
          value={file}
          onChange={selectFile}
          leftSection={<FileUp size={15} />}
          clearable
        />
        <Accordion variant="separated">
          <Accordion.Item value="columns">
            <Accordion.Control>Column guide · all {COLUMN_GUIDE.length} columns</Accordion.Control>
            <Accordion.Panel>
              <Table.ScrollContainer minWidth={850} maxHeight={320}>
                <Table striped withTableBorder verticalSpacing="xs">
                  <Table.Thead>
                    <Table.Tr><Table.Th>Column</Table.Th><Table.Th>Format / example</Table.Th><Table.Th>Meaning</Table.Th></Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {COLUMN_GUIDE.map((column) => (
                      <Table.Tr key={column.name}>
                        <Table.Td>
                          <Text size="xs" fw={700} ff="monospace">{column.name}</Text>
                          <Badge size="xs" mt={4} variant="light" color={column.required ? 'red' : 'gray'}>
                            {column.required ? 'Required' : 'Optional'}
                          </Badge>
                        </Table.Td>
                        <Table.Td>
                          <Text size="xs">{column.format}</Text>
                          <Text size="xs" c="dimmed" mt={3}>Example: {column.example}</Text>
                        </Table.Td>
                        <Table.Td><Text size="xs">{column.meaning}</Text></Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Table.ScrollContainer>
            </Accordion.Panel>
          </Accordion.Item>
          <Accordion.Item value="format">
            <Accordion.Control>CSV file format and validation</Accordion.Control>
            <Accordion.Panel>
              <Stack gap="xs">
                <Text size="sm">Save as UTF-8 CSV. Comma and semicolon separators are accepted. Keep the header row, quote cells containing commas or line breaks, and put one job in each following row.</Text>
                <Text size="sm">Maximum: 2.5 MB and 1,000 job rows. Choose a country or Global Remote before previewing; do not add a country column.</Text>
                <Text size="sm">Extra columns are ignored. Duplicate roles are skipped. Invalid rows are listed in preview, and valid rows can still be imported.</Text>
                <Text size="sm">Salary amounts require currency and interval when either amount is present. If both bounds are supplied, salary_min must not exceed salary_max.</Text>
              </Stack>
            </Accordion.Panel>
          </Accordion.Item>
        </Accordion>
        <AppFeedback icon={<ShieldAlert size={16} />} tone="warning">
          Imported jobs stay unverified: the app will not assume the posting is open, the link is exact, or sponsorship is confirmed. Review them before applying.
        </AppFeedback>

        <ModalError error={error} title="Upload issue" />

        {preview && (
          <Stack gap="xs">
            <Group gap="xs">
              <Badge color="blue" variant="light">{preview.ready_count} ready</Badge>
              <Badge color={preview.duplicate_count ? 'yellow' : 'gray'} variant="light">{preview.duplicate_count} duplicates skipped</Badge>
              <Badge color={preview.errors?.length ? 'red' : 'gray'} variant="light">{preview.errors?.length || 0} row errors</Badge>
            </Group>
            {preview.unknown_columns?.length > 0 && <Text size="xs" c="dimmed">Ignored columns: {preview.unknown_columns.join(', ')}</Text>}
            {preview.preview?.length > 0 && (
              <Table.ScrollContainer minWidth={440} maxHeight={240}>
                <Table striped highlightOnHover withTableBorder>
                  <Table.Thead><Table.Tr><Table.Th>Company</Table.Th><Table.Th>Title</Table.Th><Table.Th>Location</Table.Th></Table.Tr></Table.Thead>
                  <Table.Tbody>
                    {preview.preview.map((row, index) => (
                      <Table.Tr key={`${row.apply_url}-${index}`}>
                        <Table.Td>{row.company}</Table.Td><Table.Td>{row.title}</Table.Td><Table.Td>{row.location || '—'}</Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Table.ScrollContainer>
            )}
            {preview.errors?.length > 0 && (
              <Stack gap={2}>
                {preview.errors.slice(0, 5).map((item) => <Text key={`${item.line}-${item.message}`} size="xs" c="red">Row {item.line}: {item.message}</Text>)}
                {preview.errors.length > 5 && <Text size="xs" c="dimmed">And {preview.errors.length - 5} more row errors.</Text>}
              </Stack>
            )}
          </Stack>
        )}

        <Group justify="flex-end">
          <Button variant="default" onClick={close} disabled={loading}>Cancel</Button>
          {!preview ? (
            <Button onClick={previewFile} loading={loading} disabled={!file || !csvText || !countryCode}>Preview rows</Button>
          ) : (
            <Button onClick={importFile} loading={loading} disabled={!preview.ready_count}>
              Import {preview.ready_count} {preview.ready_count === 1 ? 'job' : 'jobs'}
            </Button>
          )}
        </Group>
      </Stack>
    </Modal>
  );
}
