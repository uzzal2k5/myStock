'use strict';

// Content of the PipaOps Contact page (templates/pipaops.ejs). Marketing copy only: every contact detail
// comes from configuration (core/config.js → developer.contact) and is hidden when not set.
// Service keys must match the communication service's InquiryService enum.

const TAGLINE = 'Simplifying IT Operations, Securing Infrastructure, Empowering Businesses.';

const SERVICES = [
  { key: 'infrastructure', icon: 'server', title: 'IT Infrastructure Management',
    text: 'Design, monitoring and day-to-day running of servers, networks, end-user devices and the assets behind them.' },
  { key: 'devops', icon: 'infinity', title: 'DevOps & Automation',
    text: 'CI/CD pipelines, infrastructure as code, containers and automated operations that cut manual work and release risk.' },
  { key: 'cloud', icon: 'cloud', title: 'Cloud & Data Center Solutions',
    text: 'Planning, migration and operation across public cloud, private cloud and on-premises data centres.' },
  { key: 'enterprise_software', icon: 'layers', title: 'Enterprise Software Solutions',
    text: 'Business applications built and integrated around how your organisation actually works.' },
  { key: 'security', icon: 'shield', title: 'Security & Compliance',
    text: 'Hardening, access control, audit trails and the evidence your security and compliance reviews ask for.' },
  { key: 'saas', icon: 'rocket', title: 'Software as a Service (SaaS)',
    text: 'Ready-to-use, multi-tenant platforms such as myStock, hosted, updated and supported for you.' },
];

const SAAS = {
  name: 'myStock',
  summary: 'The multi-tenant IT inventory and operations platform you are using now, available as a subscription for your organisation or your clients.',
  features: [
    { icon: 'server', text: 'Hardware, virtual machines, licences, domains and SSL certificates in one live inventory' },
    { icon: 'vault', text: 'Encrypted Vault Service with an audited reveal for every credential' },
    { icon: 'cart', text: 'Procurement tracking from purchase request to purchase order, with exports' },
    { icon: 'tasks', text: 'Tasks, meetings, mailbox and expiry alerts tied to the records they concern' },
    { icon: 'users', text: 'Strict tenant isolation, role-based access and AD, LDAP or SSO sign-in' },
  ],
  benefits: [
    { icon: 'chart', title: 'One trusted view', text: 'Know what you own, who uses it and what expires next.' },
    { icon: 'history', title: 'Audit-ready', text: 'Every change and credential reveal is recorded.' },
    { icon: 'rocket', title: 'Fast to start', text: 'No servers to run: PipaOps hosts, updates and supports it.' },
    { icon: 'headset', title: 'Help when you need it', text: 'Implementation, onboarding and licensing support.' },
  ],
};

// Call-to-action buttons fill in the inquiry form's service and subject.
const ACTIONS = {
  demo: { service: 'saas', subject: 'Request a demo of myStock' },
  purchase: { service: 'saas', subject: 'Purchase a myStock SaaS subscription' },
  sales: { service: 'saas', subject: 'Pricing and licensing' },
  support: { service: 'saas', subject: 'Implementation support' },
};

const INQUIRY_OPTIONS = [...SERVICES.map(({ key, title }) => [key, title]), ['other', 'Other']];

const INQUIRY_API = '/api/v1/communications/vendor-inquiries';

module.exports = { TAGLINE, SERVICES, SAAS, ACTIONS, INQUIRY_OPTIONS, INQUIRY_API };
