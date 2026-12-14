function varargout = getframe (varargin)
  % stand-in for reference runs of octave-to-fortran: draws nothing
  varargout = cell (1, max (1, nargout));
  varargout{1} = struct ('cdata', zeros (1, 1, 3, 'uint8'), 'colormap', []);
end
