// S2 DCM probe UI: pick a tildropbox connection and store only its ID.
//
// S3 will add sign-in here. Keep each action a separate button and never
// render, log or store a value read from a DCM response.
import React, { useContext, useState } from 'react';
import ReactDOM from 'react-dom';
import { AyxAppWrapper, Box, Button, Typography } from '@alteryx/ui';
import { Context as UiSdkContext, DesignerApi } from '@alteryx/react-comms';
import { DCM_NAMESPACE_FILTER, getDcmSettings, pickConnection, supportedDcmEvents } from './dcmClient';

const DCM_TYPE_CONNECTION_ID = 'ConnectionId';

interface ConnectionElement {
  '#text'?: string;
  '@DcmType'?: string;
}

const connectionIdFrom = (configuration: Record<string, unknown> | undefined): string => {
  const element = configuration?.Connection as ConnectionElement | string | undefined;
  if (typeof element === 'string') return element;
  return element?.['#text'] ?? '';
};

const errorText = (error: unknown): string => (error instanceof Error ? error.message : 'Request failed.');

const App = () => {
  const [model, handleUpdateModel] = useContext(UiSdkContext);
  const [status, setStatus] = useState<string>('');
  const [diagnostics, setDiagnostics] = useState<string[]>([]);
  const configuration = (model?.Configuration ?? {}) as Record<string, unknown>;
  const connectionId = connectionIdFrom(configuration);

  const saveConnectionId = (id: string | null) => {
    const next = { ...configuration };
    if (id) {
      next.Connection = { '#text': id, '@DcmType': DCM_TYPE_CONNECTION_ID };
    } else {
      delete next.Connection;
    }
    handleUpdateModel({ ...model, Configuration: next });
  };

  const onPick = async () => {
    setStatus('Waiting for the connection dialog...');
    try {
      const result = await pickConnection();
      setDiagnostics([
        `SetupConnection status: ${result.status ?? 'none'}`,
        `SetupConnection body keys: ${result.bodyKeys.join(', ') || '(none)'}`
      ]);
      if (result.connectionId) {
        saveConnectionId(result.connectionId);
        setStatus('Connection selected.');
      } else {
        setStatus('No connection selected.');
      }
    } catch (error) {
      setStatus(errorText(error));
    }
  };

  const onCheck = async () => {
    try {
      const settings = await getDcmSettings();
      setDiagnostics([
        `DCM settings status: ${settings.status ?? 'none'}`,
        `DcmMode: ${settings.dcmMode}`,
        `SdkAccessMode: ${settings.sdkAccessMode}`,
        `Advertised events: ${supportedDcmEvents().join(', ') || '(none found)'}`
      ]);
    } catch (error) {
      setStatus(errorText(error));
    }
  };

  return (
    <Box p={2}>
      <Typography variant="h6">{model?.ToolName ?? 'TIL DCM probe'} (spike S2)</Typography>
      <Typography variant="body2">Picker filter: {DCM_NAMESPACE_FILTER}</Typography>
      <Box mt={2}>
        <Typography variant="body2">Connection ID: {connectionId || '(none)'}</Typography>
      </Box>
      <Box mt={2} display="flex" style={{ gap: 8 }}>
        <Button variant="contained" color="primary" onClick={onPick}>
          Select DCM connection
        </Button>
        <Button variant="outlined" onClick={() => saveConnectionId(null)} disabled={!connectionId}>
          Clear
        </Button>
        <Button variant="outlined" onClick={onCheck}>
          Check DCM settings
        </Button>
      </Box>
      {status && (
        <Box mt={2}>
          <Typography variant="body2">{status}</Typography>
        </Box>
      )}
      {diagnostics.length > 0 && (
        <Box mt={2}>
          {diagnostics.map((line) => (
            <Typography key={line} variant="caption" display="block">
              {line}
            </Typography>
          ))}
        </Box>
      )}
    </Box>
  );
};

const Tool = () => (
  <DesignerApi messages={{}}>
    <AyxAppWrapper>
      <App />
    </AyxAppWrapper>
  </DesignerApi>
);

ReactDOM.render(<Tool />, document.getElementById('app'));
