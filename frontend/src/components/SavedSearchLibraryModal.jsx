import { useState } from 'react';
import {
  Modal,
  Stack,
  Group,
  Text,
  Badge,
  Button,
  ActionIcon,
  TextInput,
  Textarea,
  Card,
  Tooltip,
  Alert,
  ScrollArea,
} from '@mantine/core';
import {
  Bookmark,
  Copy,
  Edit2,
  Play,
  Trash2,
  Search,
  Clock,
} from 'lucide-react';
import { useRequestMutation } from '../hooks/useRequests';

export default function SavedSearchLibraryModal({
  opened,
  onClose,
  presets = [],
  onApplyPreset,
  onRefreshPresets,
}) {
  const [searchQuery, setSearchQuery] = useState('');
  const [editingPreset, setEditingPreset] = useState(null);
  const [editLabel, setEditLabel] = useState('');
  const [editGuidance, setEditGuidance] = useState('');
  const [editError, setEditError] = useState('');
  const { mutate } = useRequestMutation();
  const [busyPresetId, setBusyPresetId] = useState(null);
  const [actionFeedback, setActionFeedback] = useState(null);

  const filteredPresets = presets.filter((p) => {
    if (!searchQuery.trim()) return true;
    const q = searchQuery.toLowerCase();
    const labelMatch = (p.label || '').toLowerCase().includes(q);
    const countryMatch = (p.filters?.country || '').toLowerCase().includes(q);
    const guidanceMatch = (p.guidance || '').toLowerCase().includes(q);
    return labelMatch || countryMatch || guidanceMatch;
  });

  const withBusy = (preset, fn) => {
    setBusyPresetId(preset.id);
    const done = () => setBusyPresetId(null);
    const result = fn();
    if (result && typeof result.finally === 'function') return result.finally(done);
    done();
    return result;
  };

  const handleRunPreset = (preset) => withBusy(preset, () => mutate(`Could not record run for "${preset.label}".`, `/api/search/presets/${encodeURIComponent(preset.id)}/run`, { method: 'POST' }, {
    setBusy: () => {}, setError: () => {},
    onSuccess: () => { onRefreshPresets?.(); onApplyPreset?.(preset); onClose(); },
    onError: () => { onApplyPreset?.(preset); onClose(); },
  }));

  const handleDuplicate = (preset) => withBusy(preset, () => {
    setActionFeedback(null);
    return mutate('Could not duplicate preset.', `/api/search/presets/${encodeURIComponent(preset.id)}/duplicate`, {
      method: 'POST',
    }, {
      setBusy: () => {},
      setError: (message) => setActionFeedback(`Error: ${message}`),
      onSuccess: () => { onRefreshPresets?.(); setActionFeedback(`Duplicated "${preset.label}" successfully.`); },
    });
  });

  const handleDelete = (preset) => {
    if (preset.is_system) return null;
    return withBusy(preset, () => {
      setActionFeedback(null);
      return mutate('Could not delete preset.', `/api/search/presets/${encodeURIComponent(preset.id)}`, {
        method: 'DELETE',
      }, {
        setBusy: () => {},
        setError: (message) => setActionFeedback(`Error: ${message}`),
        onSuccess: () => { onRefreshPresets?.(); setActionFeedback(`Deleted "${preset.label}". Existing roles were left untouched.`); },
      });
    });
  };

  const startEdit = (preset) => {
    if (preset.is_system) return;
    setEditingPreset(preset);
    setEditLabel(preset.label || '');
    setEditGuidance(preset.guidance || '');
    setEditError('');
  };

  const saveEdit = () => {
    if (!editingPreset) return null;
    if (!editLabel.trim()) {
      setEditError('Preset name is required.');
      return null;
    }
    return withBusy(editingPreset, () => {
      setEditError('');
      return mutate('Could not update preset.', `/api/search/presets/${encodeURIComponent(editingPreset.id)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          label: editLabel.trim(),
          guidance: editGuidance.trim() || null,
        }),
      }, {
        setBusy: () => {},
        setError: setEditError,
        onSuccess: () => {
          onRefreshPresets?.();
          setEditingPreset(null);
          setActionFeedback(`Updated "${editLabel.trim()}".`);
        },
      });
    });
  };

  return (
    <>
      <Modal
        opened={opened}
        onClose={onClose}
        title={
          <Group gap="xs">
            <Bookmark size={20} />
            <Text fw={700} size="lg">Saved Search Library</Text>
          </Group>
        }
        size="lg"
        centered
      >
        <Stack gap="md">
          <Text size="sm" c="dimmed">
            Manage and run saved search criteria for markets, seniority, minimum fit, and keywords. Editing or deleting presets never alters your existing roles or applications.
          </Text>

          <TextInput
            placeholder="Search saved presets..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.currentTarget.value)}
            leftSection={<Search size={15} />}
            size="sm"
          />

          {actionFeedback && (
            <Alert
              color={actionFeedback.startsWith('Error') ? 'red' : 'blue'}
              withCloseButton
              onClose={() => setActionFeedback(null)}
              p="xs"
            >
              <Text size="xs">{actionFeedback}</Text>
            </Alert>
          )}

          <ScrollArea.Autosize mah={450}>
            <Stack gap="sm">
              {filteredPresets.length === 0 ? (
                <Text size="sm" c="dimmed" ta="center" py="xl">
                  No matching search presets found.
                </Text>
              ) : (
                filteredPresets.map((preset) => {
                  const isBusy = busyPresetId === preset.id;
                  const filters = preset.filters || {};
                  return (
                    <Card key={preset.id} withBorder radius="md" padding="sm">
                      <Stack gap="xs">
                        <Group justify="space-between" align="flex-start" wrap="wrap">
                          <Stack gap={2}>
                            <Group gap="xs" align="center">
                              <Text fw={650} size="sm">{preset.label}</Text>
                              {preset.is_system ? (
                                <Badge size="xs" variant="light" color="gray">System</Badge>
                              ) : (
                                <Badge size="xs" variant="light" color="cyan">Custom</Badge>
                              )}
                            </Group>
                            {preset.guidance && (
                              <Text size="xs" c="dimmed">{preset.guidance}</Text>
                            )}
                          </Stack>
                          <Group gap={6}>
                            <Tooltip label="Apply criteria and run search">
                              <Button
                                size="xs"
                                variant="light"
                                color="blue"
                                leftSection={<Play size={12} />}
                                onClick={() => handleRunPreset(preset)}
                                loading={isBusy}
                              >
                                Run
                              </Button>
                            </Tooltip>
                            <Tooltip label="Duplicate preset">
                              <ActionIcon
                                size="sm"
                                variant="subtle"
                                color="gray"
                                onClick={() => handleDuplicate(preset)}
                                disabled={isBusy}
                                aria-label={`Duplicate ${preset.label}`}
                              >
                                <Copy size={14} />
                              </ActionIcon>
                            </Tooltip>
                            {!preset.is_system && (
                              <>
                                <Tooltip label="Edit preset details">
                                  <ActionIcon
                                    size="sm"
                                    variant="subtle"
                                    color="gray"
                                    onClick={() => startEdit(preset)}
                                    disabled={isBusy}
                                    aria-label={`Edit ${preset.label}`}
                                  >
                                    <Edit2 size={14} />
                                  </ActionIcon>
                                </Tooltip>
                                <Tooltip label="Delete preset">
                                  <ActionIcon
                                    size="sm"
                                    variant="subtle"
                                    color="red"
                                    onClick={() => handleDelete(preset)}
                                    disabled={isBusy}
                                    aria-label={`Delete ${preset.label}`}
                                  >
                                    <Trash2 size={14} />
                                  </ActionIcon>
                                </Tooltip>
                              </>
                            )}
                          </Group>
                        </Group>

                        <Group gap="xs" wrap="wrap">
                          <Badge size="xs" variant="outline" color="gray">
                            Market: {filters.country || 'ALL'}
                          </Badge>
                          {filters.level && filters.level !== 'ALL' && (
                            <Badge size="xs" variant="outline" color="gray">
                              Seniority: {filters.level.replaceAll('_', ' ')}
                            </Badge>
                          )}
                          {filters.minimum_score > 0 && (
                            <Badge size="xs" variant="outline" color="gray">
                              Min fit: {filters.minimum_score}%
                            </Badge>
                          )}
                          {filters.search && (
                            <Badge size="xs" variant="outline" color="gray">
                              Query: "{filters.search}"
                            </Badge>
                          )}
                          {filters.hire_type && filters.hire_type !== 'ALL' && (
                            <Badge size="xs" variant="outline" color="gray">
                              Engagement: {filters.hire_type.replaceAll('_', ' ')}
                            </Badge>
                          )}
                        </Group>

                        {preset.last_run_at && (
                          <Group gap={4} c="dimmed">
                            <Clock size={11} />
                            <Text size="xs">
                              Last run: {new Date(preset.last_run_at).toLocaleString()}
                            </Text>
                          </Group>
                        )}
                      </Stack>
                    </Card>
                  );
                })
              )}
            </Stack>
          </ScrollArea.Autosize>
        </Stack>
      </Modal>

      {/* Edit Preset Sub-modal */}
      <Modal
        opened={Boolean(editingPreset)}
        onClose={() => setEditingPreset(null)}
        title="Edit Search Preset"
        size="sm"
        centered
      >
        <Stack gap="sm">
          <TextInput
            label="Preset name"
            value={editLabel}
            onChange={(e) => setEditLabel(e.currentTarget.value)}
            error={editError}
            data-autofocus
          />
          <Textarea
            label="Guidance / Search notes"
            placeholder="e.g. Focus on distributed platform roles in Germany"
            value={editGuidance}
            onChange={(e) => setEditGuidance(e.currentTarget.value)}
            minRows={2}
            maxRows={4}
          />
          <Group justify="flex-end" mt="xs">
            <Button variant="default" size="sm" onClick={() => setEditingPreset(null)}>
              Cancel
            </Button>
            <Button
              color="blue"
              size="sm"
              onClick={saveEdit}
              loading={busyPresetId === editingPreset?.id}
            >
              Save changes
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}
