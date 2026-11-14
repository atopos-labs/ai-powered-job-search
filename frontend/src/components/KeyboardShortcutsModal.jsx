import { Group, Kbd, Modal, Stack, Table, Text, Title } from '@mantine/core';

const SHORTCUT_GROUPS = [
  {
    title: 'Pipeline Triage (List View)',
    shortcuts: [
      { key: ['j', '↓'], desc: 'Select next role in list' },
      { key: ['k', '↑'], desc: 'Select previous role in list' },
      { key: ['s'], desc: 'Save or unsave active role' },
      { key: ['x', 'Space'], desc: 'Toggle selection checkbox for active role' },
      { key: ['o'], desc: 'Open exact job posting in new tab' },
      { key: ['Enter'], desc: 'Open role inspector / details' },
    ],
  },
  {
    title: 'Global Navigation & Search',
    shortcuts: [
      { key: ['Ctrl+K', '/'], desc: 'Open Command Palette & Global Search' },
      { key: ['?'], desc: 'Open this keyboard shortcuts help sheet' },
      { key: ['Esc'], desc: 'Close dialog, drawer, or command palette' },
    ],
  },
];

export default function KeyboardShortcutsModal({ opened, onClose }) {
  return (
    <Modal
      opened={opened}
      onClose={onClose}
      title={<Title order={3} size="h4">Keyboard Shortcuts</Title>}
      centered
      size="md"
      radius="lg"
      aria-label="Keyboard shortcuts help sheet"
    >
      <Stack gap="md">
        <Text size="xs" c="dimmed">
          Quick triage shortcuts are active in the role pipeline. They are disabled while typing in input fields, modals, or drawers. Destructive actions and employer submissions require explicit confirmation and have no shortcut.
        </Text>

        {SHORTCUT_GROUPS.map((group) => (
          <div key={group.title}>
            <Text size="xs" fw={700} tt="uppercase" c="dimmed" mb={6}>
              {group.title}
            </Text>
            <Table withRowBorders verticalSpacing="xs">
              <Table.Tbody>
                {group.shortcuts.map((sc) => (
                  <Table.Tr key={sc.desc}>
                    <Table.Td w={140}>
                      <Group gap={4}>
                        {sc.key.map((k) => (
                          <Kbd key={k} size="xs">{k}</Kbd>
                        ))}
                      </Group>
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">{sc.desc}</Text>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </div>
        ))}
      </Stack>
    </Modal>
  );
}
