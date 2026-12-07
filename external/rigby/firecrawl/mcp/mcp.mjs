import { createFirecrawlMcpServer } from './server.js';

const tools = new Set(['firecrawl_scrape', 'firecrawl_map']);
const { start } = createFirecrawlMcpServer({
  apiUrl: process.env.FIRECRAWL_API_URL,
  apiKey: process.env.FIRECRAWL_API_KEY,
  transport: 'httpStream',
  safeMode: true,
  fileAccess: 'upload',
  requireCredential: true,
  unstable_hooks: {
    toolFilter: (name) => tools.has(name),
    instructions: 'Use Firecrawl to read a public URL or list the URLs on a public site.',
  },
});

await start({
  transportType: 'httpStream',
  httpStream: {
    host: '127.0.0.1',
    port: 8008,
    endpoint: '/mcp',
    stateless: true,
    allowedHosts: ['localhost', '127.0.0.1'],
  },
});
