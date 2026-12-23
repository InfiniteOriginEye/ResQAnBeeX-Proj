import { connect, NatsConnection, JetStreamClient, JSONCodec } from 'nats';
import { DurableTopic, VolatileTopic } from '@resqanbeex/schemas';

export class EventBackboneClient {
  private nc?: NatsConnection;
  private js?: JetStreamClient;
  private jc = JSONCodec();

  constructor(private servers: string[] = ['nats://localhost:4222']) {}

  async connect(): Promise<void> {
    this.nc = await connect({ servers: this.servers });
    this.js = this.nc.jetstream();
  }

  async publishDurable<T>(topic: DurableTopic, payload: T): Promise<void> {
    if (!this.js) throw new Error('Event backbone not connected');
    await this.js.publish(topic, this.jc.encode(payload));
  }

  async publishVolatile<T>(topic: VolatileTopic, payload: T): Promise<void> {
    if (!this.nc) throw new Error('Event backbone not connected');
    this.nc.publish(topic, this.jc.encode(payload));
  }

  async close(): Promise<void> {
    if (this.nc) {
      await this.nc.drain();
      await this.nc.close();
    }
  }
}
