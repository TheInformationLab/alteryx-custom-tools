// Minimal client for Designer's DCM JS events.
//
// Security rule: responses can contain connection secrets. Never log,
// render or store a response body. Return only what the caller needs.

export const DCM_NAMESPACE_FILTER = 'tildropbox*';
export const PICKER_TITLE = 'TIL Dropbox (S2 probe)';
const EVENT_TIMEOUT_MS = 5 * 60 * 1000; // the picker is a modal dialog the user may keep open

interface DesignerResponse {
  status?: number;
  body?: unknown;
}

type Callback = (...args: unknown[]) => void;

interface AlteryxWindow {
  JsEvent?: (payload: string) => void;
  Callbacks?: Record<string, Callback>;
  SupportedJsEvents?: unknown;
}

const alteryx = (): AlteryxWindow | undefined =>
  (window as unknown as { Alteryx?: AlteryxWindow }).Alteryx;

const newCallbackId = (): string => {
  const bytes = new Uint32Array(2);
  window.crypto.getRandomValues(bytes);
  return `tilS2${bytes[0].toString(16)}${bytes[1].toString(16)}`;
};

export const sendEvent = (event: string, payload: object = {}): Promise<DesignerResponse> => {
  const host = alteryx();
  if (!host?.JsEvent) {
    return Promise.reject(new Error('Designer JS bridge is not available.'));
  }
  const callbacks = host.Callbacks ?? (host.Callbacks = {});
  const id = newCallbackId();
  return new Promise<DesignerResponse>((resolve, reject) => {
    const timer = window.setTimeout(() => {
      delete callbacks[id];
      reject(new Error(`${event} timed out.`));
    }, EVENT_TIMEOUT_MS);
    callbacks[id] = (...args: unknown[]) => {
      window.clearTimeout(timer);
      delete callbacks[id];
      resolve((args.length === 1 ? args[0] : args) as DesignerResponse);
    };
    host.JsEvent!(
      JSON.stringify({ ...payload, Event: event, callback: `window.Alteryx.Callbacks.${id}` })
    );
  });
};

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value);

const isSuccess = (response: DesignerResponse): boolean =>
  typeof response?.status === 'number' && response.status >= 200 && response.status < 300;

/** Top-level key names only. Safe to show: keys come from the schema, not the user. */
export const keyNames = (value: unknown): string[] => (isObject(value) ? Object.keys(value).sort() : []);

export interface PickResult {
  connectionId: string | null;
  status: number | null;
  bodyKeys: string[];
}

export const pickConnection = async (): Promise<PickResult> => {
  const response = await sendEvent('SetupConnection', {
    body: { dataSourceSchemaFilter: { title: PICKER_TITLE, value: DCM_NAMESPACE_FILTER } }
  });
  const body = response?.body;
  const nested = isObject(body) && isObject(body.connection) ? body.connection : body;
  const objectId = isObject(nested) ? nested.objectId : undefined;
  return {
    connectionId: isSuccess(response) && typeof objectId === 'string' && objectId ? objectId : null,
    status: typeof response?.status === 'number' ? response.status : null,
    bodyKeys: keyNames(body)
  };
};

export interface DcmSettings {
  status: number | null;
  dcmMode: string;
  sdkAccessMode: string;
}

export const getDcmSettings = async (): Promise<DcmSettings> => {
  const response = await sendEvent('DcmRestCall', { method: 'GET', path: '/v2/dcmsettings' });
  const body = isObject(response?.body) ? response.body : {};
  const text = (value: unknown): string => (typeof value === 'string' ? value : 'unknown');
  return {
    status: typeof response?.status === 'number' ? response.status : null,
    dcmMode: text(body.DcmMode),
    sdkAccessMode: text(body.SdkAccessMode)
  };
};

/** Names of the DCM-related events Designer says it supports. */
export const supportedDcmEvents = (): string[] => {
  const supported = alteryx()?.SupportedJsEvents;
  const names = Array.isArray(supported)
    ? supported.filter((item): item is string => typeof item === 'string')
    : keyNames(supported).filter((name) => Boolean((supported as Record<string, unknown>)[name]));
  const wanted = ['DcmRestCall', 'SetupConnection', 'MakeWebRequest', 'GetGenericOAuth'];
  return wanted.filter((name) => names.includes(name));
};
