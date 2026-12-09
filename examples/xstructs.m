% structs, struct arrays and nested structs
1;
function p = make_particle(x, v)
  p.pos = x;
  p.vel = v;
  p.mass = 1.0;
end
function p = advance(p, dt)
  p.pos = p.pos + dt * p.vel;
end
function e = kinetic(p)
  e = 0.5 * p.mass * sum(p.vel.^2);
end

opts = struct('tol', 1e-8, 'maxit', 50, 'method', 'newton');
fprintf('method %s, tol %g, maxit %d\n', opts.method, opts.tol, opts.maxit);
opts.maxit = opts.maxit * 2;
opts
if isfield(opts, 'tol')
  disp('opts has a tol field')
end
fn = fieldnames(opts)
p = make_particle([0 0], [1 2]);
for k = 1:3
  p = advance(p, 0.5);
end
p
fprintf('kinetic energy %.3f\n', kinetic(p));
for i = 1:4
  pts(i).x = i;
  pts(i).y = i^2;
end
pts
total = 0;
for i = 1:numel(pts)
  total = total + pts(i).y;
end
fprintf('sum of y = %d\n', total);
xs = [pts.x]
pts(2).y = 100;
disp(pts(2))
model.name = 'linear';
model.coef.slope = 2;
model.coef.intercept = -1;
yv = model.coef.slope * (1:3) + model.coef.intercept
model
