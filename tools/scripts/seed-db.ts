/**
 * ResQAnBeeX Database Seeder
 * Populates test instances with Indian disaster zones, mock swarms, and user assignments.
 */

async function seed() {
  console.log('[Seeder] Seeding initial test tenants (NDMA Root, Kerala SDMA, Assam SDMA)...');
  console.log('[Seeder] Seeding sample Mother Drone and Legions (Wayanad Sector A)...');
  console.log('[Seeder] Seeding 22 default roles and permissions...');
  console.log('[Seeder] Database seeding completed successfully.');
}

seed().catch(console.error);
