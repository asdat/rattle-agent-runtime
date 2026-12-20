export type Decision = { ticket: string; allowed: boolean; blocked: string[] };

export class Client {
  constructor(private readonly token: string, private readonly port = 8787) {}

  async admit(ticket: string): Promise<Decision> {
    const response = await fetch(`http://127.0.0.1:${this.port}/v1/admit`, {
      method: 'POST',
      headers: { Authorization: 'Bearer ' + this.token, 'Content-Type': 'application/json' },
      body: JSON.stringify({ ticket }),
      redirect: 'error',
      signal: AbortSignal.timeout(15000)
    });
    if (!response.ok) throw new Error(`Admission failed (${response.status})`);
    const value = await response.json() as Decision;
    if (value.ticket !== ticket || typeof value.allowed !== 'boolean' ||
        !Array.isArray(value.blocked) || !value.blocked.every(x => typeof x === 'string')) {
      throw new Error('Invalid response');
    }
    return value;
  }
}
